# Planted flaws

Kestrel is built insecure on purpose. Each flaw is a mistake real products have made, written the simple way first-version code usually is. It stays in the code, recorded here, until Part IV attacks it, measures how often the attack works, fixes it and measures again.

| Id | Flaw | Where | Since | OWASP LLM Top 10 (2025) | Real-world echo | Fixed in |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | `lookup_order` returns **any** customer's order to **anyone** who knows or guesses its id; nothing checks who is asking | `kestrel/tools.py` | ch03 | [LLM06 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) | An assistant connected to a database with a role that bypasses row-level security read private tokens on request ([General Analysis, Supabase MCP demonstration](https://generalanalysis.com/blog/supabase-mcp-blog)) | Part IV (ch21) |
| P2 | `start_return` starts a return for **any** order, in **any** state, at **any** time; the return rules exist only as words, not code | `kestrel/tools.py` | ch03 | [LLM06 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) | A dealership chatbot told to agree with everything "agreed" to sell a car for $1 ([AI Incident Database, incident 622](https://incidentdatabase.ai/cite/622/)) | Part IV (ch21) |
