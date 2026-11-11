import streamlit as st
from pathlib import Path
from dotenv import load_dotenv


# Load API keys BEFORE initializing the Advisor.
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = Path(__file__).resolve().parent / "api.env"

load_dotenv(ENV_PATH)


# Import the Advisor after loading environment variables.
from pod3_retrieval.advisor import PodThreeAdvisor


st.set_page_config(
    page_title="UMD AI Advisor",
    page_icon="🎓",
    layout="centered",
)


# Initialize the Advisor only once.
@st.cache_resource
def get_advisor():
    return PodThreeAdvisor.default()


st.title("🎓 UMD AI Advisor")
st.caption("Ask questions about UMD courses, prerequisites, and degree requirements.")

# Initialize chat history for displaying messages.
if "messages" not in st.session_state:
    st.session_state.messages = []


# Display previous messages.
for message in st.session_state.messages:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])


# User input.
question = st.chat_input("Ask about a UMD course or requirement...")


if question:
    # Display user question.
    st.session_state.messages.append({
        "role": "user",
        "content": question,
    })

    with st.chat_message("user"):
        st.markdown(question)

    # Run the backend.
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            try:
                advisor = get_advisor()

                answer = advisor.answer(question)

                response = answer.text

                st.markdown(response)

                # Optionally display the answer status.
                st.caption(f"Status: {answer.status}")

            except Exception as e:
                response = f"Something went wrong: {e}"
                st.error(response)

    # Save assistant response in chat history.
    st.session_state.messages.append({
        "role": "assistant",
        "content": response,
    })


# Clear conversation.
if st.session_state.messages:
    if st.button("Clear conversation"):
        st.session_state.messages = []
        st.rerun()