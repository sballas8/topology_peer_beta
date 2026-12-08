import streamlit as st


def render_instructor_dashboard(is_instructor):

    if not is_instructor():
        st.error("Instructor authorization required.")
        st.stop()

    st.title("ANNA — Instructor Dashboard")
    st.caption("Course management")

    homework, activities, settings = st.tabs([
        "Homework",
        "Guided Conversations",
        "Course Settings",
    ])

    with homework:
        st.subheader("Homework Management")
        st.info("Homework editor coming soon.")

    with activities:
        st.subheader("Guided Conversations")
        st.info("Conversation editor coming soon.")

    with settings:
        st.subheader("Course Settings")
        st.info("Course settings editor coming soon.")