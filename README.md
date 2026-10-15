UMD AI Advisor — BigThink AI Club
Welcome to the ultimate scheduling cheat code for UMD students.

A standard AI chatbot guesses and hallucinates, which can cost a student a full semester. We are building a Retrieval-Augmented Generation (RAG) system that looks up real UMD facts first, reads a student's actual degree audit, and generates a mathematically valid 4-year schedule backed by official citations.

🛠️ Getting Started (Local Setup)
To get the code running on your machine, open your terminal and run the following commands:

Clone the repo

Create a virtual environment: python -m venv venv

Activate it:

Mac/Linux: source venv/bin/activate

Windows: venv\Scripts\activate

Install requirements: pip install -r requirements.txt

API Keys & Security
Pod 3 will need an API key for the LLM. NEVER paste your API key directly into your code.
Create a file called .env in the root folder, put your key there (e.g., OPENAI_API_KEY=sk-...), and use the python-dotenv package to load it. The .env file is already in our .gitignore, which means Git will safely ignore it.

The Scaffolding (How This Repo Works):
This repository is not finished code—it is the framing of the house. We have structured this so all 8 team members can build their pieces at the exact same time without breaking each other's work.

contract.py: The Holy Grail. This defines the exact Python data classes and schemas for a Course, a Requirement, an Audit, and a Plan. Do not change this file without team approval. If one pod changes how data is formatted here, everyone else's code breaks.

fixtures/: The dummy data folder. Contains fake, hand-written UMD data (courses.json, requirements.json, students.json, sample_audit.txt, plan_valid.json). We use this so the AI and Engine pods can start coding today without waiting for the real data to be scraped.

tests/: The automated grading rubric. Contains test scripts like test_eligibility.py and test_plans.py. Your primary job over the next 7 weeks is to write code that makes these tests turn green using the fake data.

reference/: Helper logic (e.g., planner.py, prereq.py) to give you a starting point for complex math and graph trees.

How Each Pod Uses the Repo:
Pod 1: Data & Graph
The Goal: Turn the messy umd.io catalog into a clean graph.

Repo Usage: You must format every course you scrape to perfectly match the Course schema in contract.py. Run pytest tests/test_rule_nodes.py to prove your script correctly parses messy prerequisite sentences into clean AND/OR logic trees. Run pytest tests/test_fixtures.py to prove your output perfectly matches the blueprint.

Output: You will eventually replace the dummy fixtures/courses.json with a file containing all real UMD courses.

Pod 2: Requirements
The Goal: Turn CS and Honors program web pages into encoded machine-readable rules.

Repo Usage: You must format every graduation rule to match the Requirement schema in contract.py. Run pytest tests/test_fixtures.py to ensure your manually encoded rules don't contain any typos or schema errors.

Output: You will eventually replace the dummy fixtures/requirements.json with real UMD major/minor rules.

Pod 3: Retrieval & AI (The Brain)
The Goal: Build the RAG pipeline that searches for rules and answers user questions with strict citations.

Repo Usage: Because Pods 1 and 2 will take weeks to get the real catalog data, you will build your entire vector database and LangChain pipeline using the fake fixtures/courses.json and fixtures/requirements.json files today.

Output: A working /ask endpoint. When Pods 1 and 2 finish the real data, you simply change the file path.

Pod 4: Audit & Plan (The Engine)
The Goal: Parse a PDF transcript and calculate a valid 4-year schedule using deterministic Python logic.

Repo Usage: You use fixtures/sample_audit.txt to practice parsing a transcript. You must write an engine that passes tests/test_eligibility.py (calculating what a student can take) and tests/test_plans.py (generating the exact layout found in fixtures/plan_valid.json).

Output: The mathematical scheduling constraints that generate the final plan.

Frontend (UI & Plan View)
The Goal: Build the chat interface and the interactive 4-year plan table.

Repo Usage: The frontend hardcodes its UI to read fixtures/plan_valid.json from day one. Once Pod 4 finishes the engine, the frontend swaps the dummy file for the live engine data.

The Git Workflow (How We Build Together):
The Golden Rule: Nobody codes alone, and nobody codes directly on the main branch. Never have two people actively writing code in the exact same file on the exact same branch at the exact same time.

Branch: Create a new branch for your specific task (e.g., pod4-pdf-parser).

Pairing: If you and your partner are coding together live, share one branch. One person types, the other navigates.

Dividing: If you are coding asynchronously, split the ticket. Partner A makes pod1-api, Partner B makes pod1-json.

Code & Test: Write your logic and run pytest tests/ locally to ensure everything works. Do not submit a Pull Request unless all tests pass!

Pull Request (PR): Submit a PR to main when your feature is done.

Review & Merge: Your pod partner (or the team lead) must review the code before it is merged into the official project.

The Integration Plan (Fake Data First):
Everything is built in parallel. For the first few weeks, everyone codes against the fake fixtures/ data. In early November, we will do "The Merge" — swapping the mock JSON files out for the real UMD data. Because every pod followed the exact same contract.py blueprint, the real data will drop into place and the entire system will connect seamlessly.