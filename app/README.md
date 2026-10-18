# App

The one FastAPI application. It imports each pod's module and exposes the endpoints listed in
`contract.py` (section 7). Keep it thin: validate the request, call the pod, return the contract's shape.
Never log request bodies: they contain audits and chat history.
