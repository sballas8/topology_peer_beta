
import streamlit as st


def render_usage_dashboard(
    is_instructor,
    usage_storage,
    budget_usd,
    input_rate,
    cache_read_rate,
    cache_write_rate,
):
    if not is_instructor():
        st.error("Instructor authorization required.")
        st.stop()

    st.header("Usage & Budget")

    st.caption(
        "Course-wide model usage. No student identifiers "
        "or conversation content are stored in this database."
    )

    if st.button("Refresh usage statistics"):
        st.rerun()

    try:
        total = usage_storage.summary()
        daily = usage_storage.daily_summary()
        weekly = usage_storage.weekly_summary()
        enabled = usage_storage.requests_enabled()

    except Exception as exc:
        print(
            f"ANNA_USAGE_DASHBOARD_ERROR "
            f"type={type(exc).__name__}",
            flush=True,
        )
        st.error("Unable to retrieve usage statistics.")
        return

    # -------------------------------------------------
    # Course budget
    # -------------------------------------------------

    st.subheader("Course budget")

    spent = total["spent_usd"]
    reserved = total["reserved_usd"]
    committed = spent + reserved
    remaining = max(0.0, budget_usd - committed)

    fraction = committed / budget_usd if budget_usd > 0 else 1.0

    col1, col2 = st.columns(2)

    col1.metric("Inference allowance", f"${budget_usd:,.2f}")
    col2.metric("Remaining allowance", f"${remaining:,.2f}")

    col1, col2 = st.columns(2)

    col1.metric("Estimated expenditure", f"${spent:,.4f}")
    col2.metric("Outstanding reservations", f"${reserved:,.4f}")

    st.progress(
        min(1.0, max(0.0, fraction)),
        text=f"{100 * fraction:.2f}% of allowance committed",
    )

    if fraction >= 1.0:
        st.error("The course inference allowance is exhausted.")
    elif fraction >= 0.90:
        st.error("At least 90% of the allowance is committed.")
    elif fraction >= 0.75:
        st.warning("At least 75% of the allowance is committed.")
    elif fraction >= 0.50:
        st.info("At least 50% of the allowance is committed.")

    st.caption(
        "Remaining allowance accounts for both completed "
        "expenditure and outstanding reservations. "
        "Infrastructure expenses are not included."
    )

    st.divider()

    # -------------------------------------------------
    # Usage statistics
    # -------------------------------------------------

    st.subheader("Usage statistics")

    rows = []

    for period, data in [
        ("Last 24 hours", daily),
        ("Last 7 days", weekly),
        ("All time", total),
    ]:
        completed = data["completed_requests"]
        cost = data["spent_usd"]

        average = cost / completed if completed else 0.0

        rows.append({
            "Period": period,
            "Requests": data["total_requests"],
            "Completed": completed,
            "Estimated cost": f"${cost:,.4f}",
            "Average cost": f"${average:,.5f}",
        })

    st.table(rows)

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Completed requests",
        f'{total["completed_requests"]:,}',
    )

    col2.metric(
        "Pending requests",
        f'{total["pending_requests"]:,}',
    )

    col3.metric(
        "Uncertain requests",
        f'{total["uncertain_requests"]:,}',
    )

    if total["uncertain_requests"] > 0:
        st.warning(
            "Some requests could not be fully accounted for. "
            "Their estimated costs remain reserved."
        )

    st.caption(
        "Time windows are rolling periods based on request "
        "creation time, not calendar days or weeks."
    )

    st.divider()

    # -------------------------------------------------
    # Token usage and caching
    # -------------------------------------------------

    st.subheader("Token usage and caching")

    uncached = total["uncached_tokens"]
    cache_read = total["cache_read_tokens"]
    cache_write = total["cache_write_tokens"]
    output = total["output_tokens"]

    input_tokens = uncached + cache_read + cache_write

    hit_rate = (
        cache_read / input_tokens
        if input_tokens
        else 0.0
    )

    baseline_input_cost = (
        input_tokens * input_rate / 1_000_000
    )

    actual_input_cost = (
        uncached * input_rate
        + cache_read * cache_read_rate
        + cache_write * cache_write_rate
    ) / 1_000_000

    cache_savings = baseline_input_cost - actual_input_cost

    col1, col2 = st.columns(2)

    col1.metric("Input cache hit rate", f"{100 * hit_rate:.1f}%")
    col2.metric("Estimated net cache savings", f"${cache_savings:,.4f}")

    st.progress(hit_rate)

    st.table([
        {
            "Token category": "Uncached input",
            "Tokens": f"{uncached:,}",
        },
        {
            "Token category": "Cache reads",
            "Tokens": f"{cache_read:,}",
        },
        {
            "Token category": "Cache writes",
            "Tokens": f"{cache_write:,}",
        },
        {
            "Token category": "Total input",
            "Tokens": f"{input_tokens:,}",
        },
        {
            "Token category": "Output",
            "Tokens": f"{output:,}",
        },
    ])

    col1, col2 = st.columns(2)

    col1.metric(
        "Input cost without caching",
        f"${baseline_input_cost:,.4f}",
    )

    col2.metric(
        "Estimated input cost with caching",
        f"${actual_input_cost:,.4f}",
    )

    st.caption(
        "Net savings include cache-write charges. "
        "Caching estimates use the currently configured "
        "token prices for all historical usage."
    )

    st.divider()

    # -------------------------------------------------
    # Operational controls
    # -------------------------------------------------

    st.subheader("Operational controls")

    if enabled:
        st.success("Model requests are enabled.")

        confirmed = st.checkbox(
            "Confirm suspension of model requests",
            key="usage_confirm_suspend",
        )

        if st.button(
            "Suspend model requests",
            disabled=not confirmed,
        ):
            if not is_instructor():
                st.error("Instructor authorization required.")
                st.stop()

            try:
                usage_storage.set_requests_enabled(False)
            except Exception as exc:
                print(
                    f"ANNA_SUSPENSION_ERROR "
                    f"type={type(exc).__name__}",
                    flush=True,
                )
                st.error("Unable to suspend model requests.")
            else:
                st.rerun()

    else:
        st.warning("Model requests are suspended.")

        if st.button(
            "Resume model requests",
            type="primary",
        ):
            if not is_instructor():
                st.error("Instructor authorization required.")
                st.stop()

            try:
                usage_storage.set_requests_enabled(True)
            except Exception as exc:
                print(
                    f"ANNA_RESUME_ERROR "
                    f"type={type(exc).__name__}",
                    flush=True,
                )
                st.error("Unable to resume model requests.")
            else:
                st.rerun()

    st.caption(
        "Suspension prevents new model reservations but "
        "does not cancel requests already authorized. "
        "Students can still access their existing session "
        "conversations. Resuming does not override the "
        "course budget limit."
    )

    st.divider()

    st.caption(
        "All expenditure figures are estimates. "
        "AWS billing remains the authoritative source "
        "for actual charges."
    )
