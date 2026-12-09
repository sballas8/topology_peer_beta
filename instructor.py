
import copy
import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import streamlit as st


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, data):
    # Back up the existing file before replacing it.
    backup_dir = path.parent / "backups"
    backup_dir.mkdir(exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d-%H%M%S-%f"
    )

    if path.exists():
        backup_path = backup_dir / (
            f"{path.stem}_{timestamp}.json"
        )
        backup_path.write_bytes(path.read_bytes())

    # Write atomically so students never read a partial file.
    fd, temp_name = tempfile.mkstemp(
        dir=path.parent, suffix=".tmp"
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())

        os.replace(temp_name, path)

    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def render_homework_editor(course_dir, is_instructor):
    if not is_instructor():
        st.stop()

    st.subheader("Homework Management")

    homework_dir = course_dir / "homework"
    homework_dir.mkdir(parents=True, exist_ok=True)

    @st.dialog("Create homework assignment")
    def create_homework():
        title = st.text_input("Assignment title")

        week = st.number_input(
            "Week",
            min_value=1,
            value=1,
            step=1,
        )

        st.caption(
            "New assignments are unpublished by default."
        )

        cancel_col, create_col = st.columns(2)

        with cancel_col:
            if st.button("Cancel"):
                st.rerun()

        with create_col:
            if st.button("Create assignment", type="primary"):
                if not is_instructor():
                    st.stop()

                if not title.strip():
                    st.error("Please enter an assignment title.")
                    return

                assignment_id = "hw_" + uuid.uuid4().hex[:12]

                data = {
                    "id": assignment_id,
                    "title": title.strip(),
                    "available": False,
                    "week": int(week),
                    "problems": [
                        {
                            "id": "p_" + uuid.uuid4().hex[:12],
                            "number": 1,
                            "title": "New problem",
                            "statement": "",
                        }
                    ],
                }

                path = homework_dir / f"{assignment_id}.json"

                try:
                    save_json(path, data)
                except OSError as exc:
                    st.error(f"Unable to create assignment: {exc}")
                    return

                st.rerun()

    if st.button("Create new homework assignment"):
        create_homework()

    files = sorted(homework_dir.glob("*.json"))

    if not files:
        st.info("No homework assignments found.")
        return

    assignments = {p.name: load_json(p) for p in files}
    assignments = dict(
        sorted(
            assignments.items(),
            key=lambda item: (
                item[1].get("week", 1),
                item[1]["title"].casefold(),
            ),
        )
    )

    selected = st.selectbox(
        "Select assignment",
        list(assignments),
        format_func=lambda name: (
            assignments[name]["title"]
            + (
                " — Published"
                if assignments[name].get("available", True)
                else " — Draft"
            )
        ),
    )

    path = homework_dir / selected
    editor_key = f"homework_editor_{selected}"

    if editor_key not in st.session_state:
        st.session_state[editor_key] = {
            "data": copy.deepcopy(assignments[selected]),
            "original": path.read_bytes(),
            "revision": uuid.uuid4().hex,
        }

    editor = st.session_state[editor_key]
    hw = editor["data"]
    prefix = editor_key + "_" + editor["revision"]

    hw["title"] = st.text_input(
        "Assignment title",
        value=hw["title"],
        key=f"{prefix}_title",
    )

    hw["week"] = st.number_input(
        "Week",
        min_value=1,
        step=1,
        value=int(hw.get("week", 1)),
        key=f"{prefix}_week",
    )

    hw["available"] = st.checkbox(
        "Published — visible to students",
        value=hw.get("available", True),
        key=f"{prefix}_available",
    )

    st.divider()
    st.subheader("Problems")

    for i, problem in enumerate(hw["problems"]):
        problem["number"] = i + 1
        pkey = f"{prefix}_{problem['id']}"

        with st.expander(
            f"Problem {i + 1}: {problem['title']}"
        ):
            problem["title"] = st.text_input(
                "Problem title",
                value=problem["title"],
                key=f"{pkey}_title",
            )

            problem["statement"] = st.text_area(
                "Problem statement (Markdown and LaTeX)",
                value=problem["statement"],
                height=180,
                key=f"{pkey}_statement",
            )

            st.caption("Student preview")
            st.markdown(problem["statement"])
            
            st.divider()
            st.markdown("**Instructor-only tutoring material**")

            problem["tutor_instructions"] = st.text_area(
                "Tutor instructions (optional)",
                value=problem.get("tutor_instructions", ""),
                height=150,
                key=f"{pkey}_tutor_instructions",
                help=(
                    "Problem-specific pedagogical guidance, "
                    "preferred hints, common misconceptions, "
                    "and relevant mathematical results."
                ),
            )

            problem["reference_solution"] = st.text_area(
                "Reference solution (optional)",
                value=problem.get("reference_solution", ""),
                height=220,
                key=f"{pkey}_reference_solution",
                help=(
                    "A mathematical solution for the tutor to "
                    "consult when guiding the student."
                ),
            )

            if problem["reference_solution"].strip():
                st.caption("Reference solution preview")
                st.markdown(problem["reference_solution"])

            st.caption(
                "These fields are not displayed in Student View, "
                "but their contents are supplied to the AI tutor."
            )

            st.divider()
            
            up_col, down_col = st.columns(2)

            with up_col:
                if st.button(
                    "↑ Move up",
                    key=f"{pkey}_up",
                    disabled=(i == 0),
                ):
                    hw["problems"][i - 1], hw["problems"][i] = (
                        hw["problems"][i],
                        hw["problems"][i - 1],
                    )
                    st.rerun()

            with down_col:
                if st.button(
                    "↓ Move down",
                    key=f"{pkey}_down",
                    disabled=(i == len(hw["problems"]) - 1),
                ):
                    hw["problems"][i], hw["problems"][i + 1] = (
                        hw["problems"][i + 1],
                        hw["problems"][i],
                    )
                    st.rerun()

            @st.dialog("Remove homework problem?")
            def confirm_remove():
                st.warning(
                    f"Are you sure you want to remove "
                    f"Problem {i + 1}: {problem['title']}?"
                )

                cancel_col, confirm_col = st.columns(2)

                with cancel_col:
                    if st.button(
                        "Cancel",
                        key=f"{pkey}_cancel_remove",
                    ):
                        st.rerun()

                with confirm_col:
                    if st.button(
                        "Yes, remove problem",
                        type="primary",
                        key=f"{pkey}_confirm_remove",
                    ):
                        if not is_instructor():
                            st.stop()

                        hw["problems"].pop(i)
                        st.rerun()

            if st.button(
                "Remove problem",
                key=f"{pkey}_remove",
            ):
                confirm_remove()

    if st.button("Add problem", key=f"{prefix}_add"):
        hw["problems"].append({
            "id": "p_" + uuid.uuid4().hex[:12],
            "number": len(hw["problems"]) + 1,
            "title": "New problem",
            "statement": "",
        })
        st.rerun()

    st.divider()

    save_col, discard_col = st.columns(2)

    with save_col:
        if st.button(
            "Save assignment",
            type="primary",
            key=f"{prefix}_save",
        ):
            if not is_instructor():
                st.stop()

            if not hw["title"].strip():
                st.error("The assignment needs a title.")

            elif not hw["problems"]:
                st.error("Add at least one problem.")

            elif any(
                not p["title"].strip()
                or not p["statement"].strip()
                for p in hw["problems"]
            ):
                st.error(
                    "Every problem needs a title and statement."
                )

            elif path.read_bytes() != editor["original"]:
                st.error(
                    "The file has changed since you opened it. "
                    "Discard your edits and reload before saving."
                )

            else:
                for i, problem in enumerate(hw["problems"]):
                    problem["number"] = i + 1

                try:
                    save_json(path, hw)
                    editor["original"] = path.read_bytes()
                    st.success("Assignment saved successfully.")

                except OSError as exc:
                    st.error(f"Unable to save assignment: {exc}")

    with discard_col:
        if st.button(
            "Discard unsaved changes",
            key=f"{prefix}_discard",
        ):
            del st.session_state[editor_key]
            st.rerun()


def render_instructor_dashboard(is_instructor, course_dir):
    if not is_instructor():
        st.error("Instructor authorization required.")
        st.stop()

    course_dir = Path(course_dir)

    st.title("ANNA — Instructor Dashboard")
    st.caption("Course management")

    homework, activities, settings = st.tabs([
        "Homework",
        "Guided Conversations",
        "Course Settings",
    ])

    with homework:
        render_homework_editor(course_dir, is_instructor)

    with activities:
        st.subheader("Guided Conversations")
        st.info("Conversation editor coming soon.")

    with settings:
        st.subheader("Course Settings")
        st.info("Course settings editor coming soon.")
