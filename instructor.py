
import copy
import json
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import io
import stat
import zipfile

import streamlit as st

from instructor_usage import render_usage_dashboard


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_text(path, content):
    backup_dir = path.parent / "backups"
    backup_dir.mkdir(exist_ok=True)

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%d-%H%M%S-%f"
    )

    if path.exists():
        backup_path = backup_dir / (
            f"{path.stem}_{timestamp}{path.suffix}"
        )
        backup_path.write_bytes(path.read_bytes())

    fd, temp_name = tempfile.mkstemp(
        dir=path.parent,
        suffix=".tmp",
    )

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())

        os.replace(temp_name, path)

    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


def save_json(path, data):
    content = json.dumps(
        data,
        indent=2,
        ensure_ascii=False,
    ) + "\n"

    save_text(path, content)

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
def render_activity_editor(course_dir, is_instructor):
    if not is_instructor():
        st.stop()

    st.subheader("Guided Conversation Management")

    activity_dir = course_dir / "activities"
    activity_dir.mkdir(parents=True, exist_ok=True)

    @st.dialog("Create new week")
    def create_week():
        existing_weeks = {
            load_json(p)["week"]
            for p in activity_dir.glob("*.json")
        }

        next_week = max(existing_weeks, default=0) + 1

        week_number = st.number_input(
            "Week number",
            min_value=1,
            value=next_week,
            step=1,
        )

        cancel_col, create_col = st.columns(2)

        with cancel_col:
            if st.button("Cancel"):
                st.rerun()

        with create_col:
            if st.button("Create week", type="primary"):
                if not is_instructor():
                    st.stop()

                week_number = int(week_number)

                if week_number in existing_weeks:
                    st.error("This week already exists.")
                    return

                path = activity_dir / f"week_{week_number:02d}.json"

                if path.exists():
                    st.error("This file already exists.")
                    return

                data = {
                    "week": week_number,
                    "title": f"Week {week_number} conversations",
                    "items": [],
                }

                try:
                    save_json(path, data)
                except OSError as exc:
                    st.error(f"Unable to create week: {exc}")
                    return

                st.rerun()

    if st.button("Create new week"):
        create_week()

    files = sorted(activity_dir.glob("*.json"))

    if not files:
        st.info("No guided conversations found.")
        return

    weeks = {p.name: load_json(p) for p in files}

    weeks = dict(
        sorted(
            weeks.items(),
            key=lambda item: item[1].get("week", 1),
        )
    )

    selected = st.selectbox(
        "Select week",
        list(weeks),
        format_func=lambda name: (
            f"Week {weeks[name]['week']}"
        ),
        key="activity_week_selector",
    )

    path = activity_dir / selected
    editor_key = f"activity_editor_{selected}"

    if editor_key not in st.session_state:
        st.session_state[editor_key] = {
            "data": copy.deepcopy(weeks[selected]),
            "original": path.read_bytes(),
            "revision": uuid.uuid4().hex,
        }

    editor = st.session_state[editor_key]
    week = editor["data"]
    prefix = editor_key + "_" + editor["revision"]

    st.caption(
        "Changes become visible to students "
        "only after saving the week."
    )

    for i, activity in enumerate(week["items"]):
        akey = f"{prefix}_{activity['id']}"

        status = (
            "Published"
            if activity.get("available", True)
            else "Draft"
        )

        with st.expander(
            f"{i + 1}. {activity['title']} — {status}"
        ):
            activity["title"] = st.text_input(
                "Conversation title",
                value=activity["title"],
                key=f"{akey}_title",
            )

            activity["available"] = st.checkbox(
                "Published — visible to students",
                value=activity.get("available", True),
                key=f"{akey}_available",
            )

            st.markdown("**Student-facing material**")

            activity["statement"] = st.text_area(
                "Conversation statement",
                value=activity.get("statement", ""),
                height=150,
                key=f"{akey}_statement",
            )

            activity["deliverable"] = st.text_area(
                "Expected deliverable",
                value=activity.get("deliverable", ""),
                height=150,
                key=f"{akey}_deliverable",
            )

            st.caption("Student preview")
            st.markdown(activity["statement"])

            if activity["deliverable"].strip():
                st.markdown("**Deliverable**")
                st.markdown(activity["deliverable"])

            st.divider()
            st.markdown("**Instructor-only tutoring material**")

            activity["initial_prompt"] = st.text_area(
                "Initial tutor prompt",
                value=activity.get("initial_prompt", ""),
                height=180,
                key=f"{akey}_initial_prompt",
                help=(
                    "Guidance for the opening message only. "
                    "ANNA uses this to initiate the conversation."
                ),
            )

            activity["tutor_instructions"] = st.text_area(
                "Tutor instructions",
                value=activity.get("tutor_instructions", ""),
                height=250,
                key=f"{akey}_tutor_instructions",
                help=(
                    "Pedagogical guidance that applies "
                    "throughout the conversation."
                ),
            )

            st.divider()

            up_col, down_col = st.columns(2)

            with up_col:
                if st.button(
                    "↑ Move up",
                    key=f"{akey}_up",
                    disabled=(i == 0),
                ):
                    week["items"][i - 1], week["items"][i] = (
                        week["items"][i],
                        week["items"][i - 1],
                    )
                    st.rerun()

            with down_col:
                if st.button(
                    "↓ Move down",
                    key=f"{akey}_down",
                    disabled=(i == len(week["items"]) - 1),
                ):
                    week["items"][i], week["items"][i + 1] = (
                        week["items"][i + 1],
                        week["items"][i],
                    )
                    st.rerun()
            @st.dialog("Remove guided conversation?")
            def confirm_remove_activity(activity_id, title):
                st.warning(
                    f"Are you sure you want to remove "
                    f"'{title}'?"
                )

                st.caption(
                    "The removal will not become permanent "
                    "until you save the week."
                )

                cancel_col, confirm_col = st.columns(2)

                with cancel_col:
                    if st.button(
                        "Cancel",
                        key=f"{prefix}_{activity_id}_cancel",
                    ):
                        st.rerun()

                with confirm_col:
                    if st.button(
                        "Yes, remove conversation",
                        type="primary",
                        key=f"{prefix}_{activity_id}_confirm",
                    ):
                        if not is_instructor():
                            st.stop()

                        week["items"] = [
                            a for a in week["items"]
                            if a["id"] != activity_id
                        ]

                        st.rerun()

            if st.button(
                "Remove conversation",
                key=f"{akey}_remove",
            ):
                confirm_remove_activity(
                    activity["id"],
                    activity["title"],
                )

    if not week["items"]:
        st.info("There are no conversations in this week yet.")

    if st.button(
        "Add conversation",
        key=f"{prefix}_add",
    ):
        if not is_instructor():
            st.stop()

        week["items"].append({
            "id": "activity_" + uuid.uuid4().hex[:12],
            "title": "New conversation",
            "available": False,
            "statement": "",
            "initial_prompt": "",
            "tutor_instructions": "",
            "deliverable": "",
        })

        st.rerun()
    
    st.divider()

    save_col, discard_col = st.columns(2)

    with save_col:
        if st.button(
            "Save week",
            type="primary",
            key=f"{prefix}_save",
        ):
            if not is_instructor():
                st.stop()

            if any(
                not a["title"].strip()
                for a in week["items"]
            ):
                st.error(
                    "Every conversation needs a title."
                )

            elif any(
                a.get("available", True)
                and (
                    not a["statement"].strip()
                    or not a["initial_prompt"].strip()
                )
                for a in week["items"]
            ):
                st.error(
                    "Published conversations need a statement "
                    "and an initial tutor prompt."
                )

            elif path.read_bytes() != editor["original"]:
                st.error(
                    "The file has changed since you opened it. "
                    "Discard your edits and reload before saving."
                )

            else:
                try:
                    save_json(path, week)
                    editor["original"] = path.read_bytes()
                    st.success("Week saved successfully.")

                except OSError as exc:
                    st.error(f"Unable to save week: {exc}")

    with discard_col:
        if st.button(
            "Discard unsaved changes",
            key=f"{prefix}_discard",
        ):
            del st.session_state[editor_key]
            st.rerun()
            
def render_course_settings(course_dir, is_instructor):
    if not is_instructor():
        st.stop()

    st.subheader("Course Settings")

    st.markdown("### General tutoring instructions")

    st.caption(
        "These instructions govern ANNA's pedagogical "
        "behavior across homework, guided conversations, "
        "and freeform discussions."
    )

    path = course_dir / "prompts" / "tutor_prompt2.txt"

    editor_key = "general_tutor_prompt_editor"

    if editor_key not in st.session_state:
        st.session_state[editor_key] = {
            "text": path.read_text(encoding="utf-8"),
            "original": path.read_bytes(),
            "revision": uuid.uuid4().hex,
        }

    editor = st.session_state[editor_key]
    prefix = editor_key + "_" + editor["revision"]

    editor["text"] = st.text_area(
        "General tutor prompt",
        value=editor["text"],
        height=650,
        key=f"{prefix}_text",
    )

    changed = (
        editor["text"].encode("utf-8")
        != editor["original"]
    )

    st.caption(
        f"{len(editor['text']):,} characters · "
        f"{len(editor['text'].split()):,} words"
    )

    if changed:
        st.warning("You have unsaved changes.")
    else:
        st.caption("No unsaved changes.")

    with st.expander("Formatted prompt preview"):
        st.markdown(editor["text"])

    @st.dialog("Save general tutor prompt?")
    def confirm_save():
        st.warning(
            "This change will affect subsequent tutoring "
            "responses across the entire course."
        )

        st.caption(
            "The previous prompt will be backed up automatically."
        )

        cancel_col, confirm_col = st.columns(2)

        with cancel_col:
            if st.button("Cancel"):
                st.rerun()

        with confirm_col:
            if st.button("Yes, save prompt", type="primary"):
                if not is_instructor():
                    st.stop()

                if not editor["text"].strip():
                    st.error("The tutor prompt cannot be empty.")
                    return

                if path.read_bytes() != editor["original"]:
                    st.error(
                        "The prompt has changed on disk. "
                        "Discard your edits and reload."
                    )
                    return

                try:
                    save_text(path, editor["text"])
                    editor["original"] = path.read_bytes()

                except OSError as exc:
                    st.error(f"Unable to save prompt: {exc}")
                    return

                st.session_state["prompt_saved"] = True
                st.rerun()

    save_col, discard_col = st.columns(2)

    with save_col:
        if st.button(
            "Save tutor prompt",
            type="primary",
            disabled=not changed,
            key=f"{prefix}_save",
        ):
            confirm_save()

    with discard_col:
        if st.button(
            "Discard unsaved changes",
            disabled=not changed,
            key=f"{prefix}_discard",
        ):
            del st.session_state[editor_key]
            st.rerun()

    if st.session_state.pop("prompt_saved", False):
        st.success("General tutor prompt saved successfully.")

def render_course_knowledge(course_dir, is_instructor):
    if not is_instructor():
        st.stop()

    st.subheader("Course Knowledge")

    knowledge_dir = course_dir / "knowledge"
    knowledge_dir.mkdir(parents=True, exist_ok=True)

    course_path = course_dir / "course.json"
    course_data = load_json(course_path)

    # Current course week
    current_week = int(course_data.get("current_week", 0))

    selected_week = st.number_input(
        "Current course week",
        min_value=0,
        max_value=15,
        value=current_week,
        step=1,
        help=(
            "ANNA receives general course knowledge and "
            "all weekly knowledge through this week. "
            "Week 0 includes only general knowledge."
        ),
        key="knowledge_current_week",
    )

    if st.button(
        "Update current week",
        disabled=(selected_week == current_week),
    ):
        if not is_instructor():
            st.stop()

        try:
            updated_course = load_json(course_path)
            updated_course["current_week"] = int(selected_week)
            save_json(course_path, updated_course)
            st.rerun()

        except OSError as exc:
            st.error(f"Unable to update course week: {exc}")

    st.caption(
        f"Active course knowledge: general knowledge "
        f"and weeks 1–{current_week}."
        if current_week > 0
        else "Active course knowledge: general knowledge only."
    )

    st.divider()

    # Knowledge document selection
    documents = {
        "General course knowledge": "general.txt",
    }

    for week in range(1, 16):
        documents[f"Week {week}"] = f"week_{week:02d}.txt"

    def document_is_dirty(filename):
        state = st.session_state.get(
            f"knowledge_editor_{filename}"
        )

        if state is None:
            return False

        return (
            state["text"].encode("utf-8")
            != (state["original"] or b"")
        )

    def document_label(title):
        if document_is_dirty(documents[title]):
            return f"{title} *"

        return title

    selected = st.selectbox(
        "Select knowledge document",
        list(documents),
        format_func=document_label,
        key="knowledge_document_selector",
    )

    filename = documents[selected]
    path = knowledge_dir / filename

    editor_key = f"knowledge_editor_{filename}"

    if editor_key not in st.session_state:
        original = path.read_bytes() if path.exists() else None

        st.session_state[editor_key] = {
            "text": original.decode("utf-8") if original else "",
            "original": original,
            "revision": uuid.uuid4().hex,
        }

    editor = st.session_state[editor_key]
    prefix = editor_key + "_" + editor["revision"]

    if filename == "general.txt":
        st.caption("Always included in ANNA's course knowledge.")
    elif int(filename[5:7]) <= current_week:
        st.caption("Included in ANNA's active course knowledge.")
    else:
        st.caption("Future material — not yet supplied to ANNA.")
    
    def update_knowledge_draft():
        editor["text"] = st.session_state[f"{prefix}_text"]
    
    editor["text"] = st.text_area(
        "Mathematical course knowledge",
        value=editor["text"],
        height=500,
        key=f"{prefix}_text",
        on_change=update_knowledge_draft,
        help=(
            "Include definitions, theorems, notation, "
            "mathematical conventions, and course-specific "
            "expectations."
        ),
    )

    changed = (
        editor["text"].encode("utf-8")
        != (editor["original"] or b"")
    )

    st.caption(
        f"{len(editor['text']):,} characters · "
        f"{len(editor['text'].split()):,} words"
    )

    if changed:
        st.warning("You have unsaved changes.")

    with st.expander("Formatted document preview"):
        st.markdown(editor["text"])

    # Identify all documents with unsaved changes.
    dirty_documents = [
        (title, name)
        for title, name in documents.items()
        if document_is_dirty(name)
    ]

    if dirty_documents:
        count = len(dirty_documents)

        st.warning(
            f"{count} knowledge document(s) "
            "have unsaved changes."
        )

        st.caption(
            ", ".join(
                title for title, name in dirty_documents
            )
        )
    else:
        st.caption("All knowledge documents are saved.")

    def save_knowledge_documents(targets):
        if not is_instructor():
            st.stop()

        # Check every target for external changes
        # before writing any files.
        try:
            for title, name in targets:
                target_path = knowledge_dir / name
                target_editor = st.session_state[
                    f"knowledge_editor_{name}"
                ]

                disk_content = (
                    target_path.read_bytes()
                    if target_path.exists()
                    else None
                )

                if disk_content != target_editor["original"]:
                    st.error(
                        f"{title} has changed on disk. "
                        "Discard its unsaved changes and "
                        "reload before saving."
                    )
                    return

        except OSError as exc:
            st.error(f"Unable to check knowledge files: {exc}")
            return

        # Save each modified document.
        saved_count = 0

        try:
            for title, name in targets:
                target_path = knowledge_dir / name
                target_editor = st.session_state[
                    f"knowledge_editor_{name}"
                ]

                save_text(
                    target_path,
                    target_editor["text"],
                )

                target_editor["original"] = (
                    target_path.read_bytes()
                )

                saved_count += 1

        except OSError as exc:
            st.error(
                f"Saved {saved_count} of {len(targets)} "
                f"documents before encountering an error: {exc}"
            )
            return

        st.session_state["knowledge_saved"] = saved_count
        st.rerun()

    save_col, save_all_col = st.columns(2)

    with save_col:
        if st.button(
            "Save current document",
            disabled=not changed,
            key=f"{prefix}_save",
        ):
            save_knowledge_documents(
                [(selected, filename)]
            )

    with save_all_col:
        if st.button(
            "Save all knowledge changes",
            type="primary",
            disabled=not dirty_documents,
            key="knowledge_save_all",
        ):
            save_knowledge_documents(dirty_documents)

    if st.button(
        "Discard current changes",
        disabled=not changed,
        key=f"{prefix}_discard",
    ):
        del st.session_state[editor_key]
        st.rerun()

    saved_count = st.session_state.pop(
        "knowledge_saved", 0
    )

    if saved_count:
        st.success(
            f"Successfully saved {saved_count} "
            "knowledge document(s)."
        )

    st.divider()

    # Cumulative knowledge preview
    active_documents = [
        ("General course knowledge", "general.txt")
    ]

    for week in range(1, current_week + 1):
        active_documents.append(
            (f"Week {week}", f"week_{week:02d}.txt")
        )

    sections = []

    for title, name in active_documents:
        document_path = knowledge_dir / name

        if document_path.exists():
            content = document_path.read_text(
                encoding="utf-8"
            ).strip()

            if content:
                sections.append(f"## {title}\n\n{content}")

    cumulative = "\n\n".join(sections)

    st.markdown("### Cumulative course knowledge")

    st.caption(
        f"{len(sections)} nonempty active documents · "
        f"{len(cumulative):,} characters · "
        f"{len(cumulative.split()):,} words"
    )

    with st.expander("Preview cumulative knowledge"):
        if cumulative:
            st.markdown(cumulative)
        else:
            st.info("No active course knowledge has been added.")

def render_course_export(course_dir, is_instructor):
    if not is_instructor():
        st.stop()

    st.divider()
    st.subheader("Course Content Export")

    st.write(
        "Download a ZIP archive of all saved course content, "
        "including unpublished assignments, guided conversations, "
        "tutor instructions, and future course knowledge."
    )

    include_backups = st.checkbox(
        "Include historical file backups",
        value=False,
        key="export_include_backups",
    )

    st.caption(
        "Student data, authentication credentials, "
        "and server configuration are not included. "
        "Unsaved edits are not included."
    )

    if st.button(
        "Prepare course export",
        key="prepare_course_export",
    ):
        if not is_instructor():
            st.stop()

        try:
            files = []

            course_path = course_dir / "course.json"

            if course_path.is_file() and not course_path.is_symlink():
                files.append(course_path)

            allowed_directories = {
                "homework": ".json",
                "activities": ".json",
                "prompts": ".txt",
                "knowledge": ".txt",
            }

            for directory, suffix in allowed_directories.items():
                folder = course_dir / directory

                if not folder.is_dir() or folder.is_symlink():
                    continue

                folders = [folder]

                if include_backups:
                    backup_folder = folder / "backups"

                    if (
                        backup_folder.is_dir()
                        and not backup_folder.is_symlink()
                    ):
                        folders.append(backup_folder)

                for source in folders:
                    for path in sorted(source.glob(f"*{suffix}")):
                        if stat.S_ISREG(path.lstat().st_mode):
                            files.append(path)

            if include_backups:
                backup_folder = course_dir / "backups"

                if (
                    backup_folder.is_dir()
                    and not backup_folder.is_symlink()
                ):
                    for path in sorted(
                        backup_folder.glob("course_*.json")
                    ):
                        if stat.S_ISREG(path.lstat().st_mode):
                            files.append(path)

            buffer = io.BytesIO()

            with zipfile.ZipFile(
                buffer,
                mode="w",
                compression=zipfile.ZIP_DEFLATED,
            ) as archive:
                for path in files:
                    relative_path = path.relative_to(course_dir)

                    archive.writestr(
                        f"course/{relative_path.as_posix()}",
                        path.read_bytes(),
                    )

            timestamp = datetime.now(timezone.utc).strftime(
                "%Y%m%d-%H%M%S"
            )

            st.session_state["course_export"] = {
                "data": buffer.getvalue(),
                "filename": f"anna_course_{timestamp}.zip",
                "file_count": len(files),
                "include_backups": include_backups,
                "created": timestamp,
            }

        except OSError as exc:
            st.session_state.pop("course_export", None)
            st.error(f"Unable to prepare course export: {exc}")

    export = st.session_state.get("course_export")

    if export:
        if export["include_backups"] != include_backups:
            st.info(
                "Export options have changed. "
                "Prepare a new export before downloading."
            )
        else:
            st.success(
                f"Export prepared: {export['file_count']} files "
                f"({len(export['data']) / 1024:.1f} KB)."
            )

            st.download_button(
                "Download course archive",
                data=export["data"],
                file_name=export["filename"],
                mime="application/zip",
                type="primary",
                key="download_course_export",
            )

            st.caption(
                "This archive contains the saved content at "
                "the time it was prepared. Prepare a new export "
                "after making further course changes."
            )


def render_instructor_dashboard(
    is_instructor,
    course_dir,
    usage_storage,
    budget_usd,
    input_rate,
    cache_read_rate,
    cache_write_rate,
):
    if not is_instructor():
        st.error("Instructor authorization required.")
        st.stop()

    course_dir = Path(course_dir)

    st.title("ANNA — Instructor Dashboard")
    st.caption("Course management")

    homework, activities, knowledge, settings, usage = st.tabs([
        "Homework",
        "Guided Conversations",
        "Course Knowledge",
        "Course Settings",
        "Usage & Budget",
    ])

    with homework:
        render_homework_editor(course_dir, is_instructor)

    with activities:
        render_activity_editor(course_dir, is_instructor)

    with knowledge:
        render_course_knowledge(course_dir, is_instructor)

    with settings:
        render_course_settings(course_dir, is_instructor)
        render_course_export(course_dir, is_instructor)

    with usage:
        render_usage_dashboard(
            is_instructor=is_instructor,
            usage_storage=usage_storage,
            budget_usd=budget_usd,
            input_rate=input_rate,
            cache_read_rate=cache_read_rate,
            cache_write_rate=cache_write_rate,
        )

