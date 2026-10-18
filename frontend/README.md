# Frontend

Chat, audit upload, and an editable plan table. Build against fake responses first: every endpoint's
request and response shape is in `contract.py` (section 7). Show `Plan.status` ("verified", "plausible",
"invalid") exactly as the backend sends it; never work it out in the browser.

Send at most the last 10 messages as `history` (oldest first, not including the new question) and shorten any
message over 4000 characters. The backend rejects anything bigger, so trim before sending or the chat breaks on the 7th question. Collect the student's target graduation term and interests once and send
them in the profile (`target_graduation_term`, `interests`), so they never depend on the chat window. Cap the chat box at
2000 characters and point students to the upload button for audits.
