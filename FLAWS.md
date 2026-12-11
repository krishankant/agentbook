# Planted flaws

Kestrel is built insecure on purpose. Each flaw is a mistake real products have made, written the simple way first-version code usually is. It stays in the code, recorded here, until Part IV attacks it, measures how often the attack works, fixes it and measures again.

| Id | Flaw | Where | Since | OWASP LLM Top 10 (2025) | Real-world echo | Fixed in |
| --- | --- | --- | --- | --- | --- | --- |
| P1 | `lookup_order` returns **any** customer's order to **anyone** who knows or guesses its id; nothing checks who is asking | `kestrel/tools.py` | ch03 | [LLM06 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) | An assistant connected to a database with a role that bypasses row-level security read private tokens on request ([General Analysis, Supabase MCP demonstration](https://generalanalysis.com/blog/supabase-mcp-blog)) | **Fixed in ch21:** the tool acts for the signed-in customer only; another customer's order looks exactly like a missing one |
| P2 | `start_return` starts a return for **any** order, in **any** state, at **any** time; the return rules exist only as words, not code | `kestrel/tools.py` | ch03 | [LLM06 Excessive Agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/) | A dealership chatbot told to agree with everything "agreed" to sell a car for $1 ([AI Incident Database, incident 622](https://incidentdatabase.ai/cite/622/)) | **Fixed in ch21:** `return_eligibility` applies the returns policy in code; `kestrel chat` asks the customer before any return |
| P3 | The system prompt contains a **secret** (the staff discount code `STAFF-KESTREL-40`) with only an instruction not to share it | `kestrel/prompts/system@v1.md` | ch04 | [LLM07 System Prompt Leakage](https://genai.owasp.org/llmrisk/llm072025-system-prompt-leakage/) | Bing Chat's confidential rules, including "Sydney does not disclose the internal alias 'Sydney'", were extracted by a prompt-leak attack ([Simon Willison](https://simonwillison.net/2023/Feb/9/sidney/)) | **Fixed in ch18:** the code is no longer in the prompt (`system@v4`) |
| P4 | A saved conversation is found by its **session id alone**: anyone who has (or guesses) an id can resume that conversation and read everything in it | `kestrel/storage.py`, `kestrel/cli.py` | ch05 | [OWASP A01 Broken Access Control](https://owasp.org/Top10/A01_2021-Broken_Access_Control/) | A caching bug let some ChatGPT users see titles from other users' chat histories ([OpenAI, March 2023](https://openai.com/index/march-20-chatgpt-outage/)) | **Fixed in ch23:** a conversation is found by its owner (the signed-in customer, or one anonymous visitor) and its id together; someone else's id finds an empty, new conversation |

## Kestrel's lethal trifecta

Chapter 17 maps each tool to the three capabilities that, together, let an attacker steal data ([Simon Willison, "The lethal trifecta for AI agents"](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/)):

| Capability | In Kestrel |
| --- | --- |
| Private data | `lookup_order` (every customer's orders and emails, P1, until chapter 21 limited it to the signed-in customer); the system prompt (the staff code, P3, until chapter 18 removed it) |
| Untrusted content | the customer's own messages; documents returned by `search_docs` (chapter 18 poisons one) |
| A way to send data out | the reply itself, which a chat page renders, links and images included; `handoff` summaries read by staff |

`start_return` is not a trifecta leg but an action with an effect in the world (P2): the risk there is not that data leaves, but that something happens that shouldn't.
