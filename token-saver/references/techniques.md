# Token-saving techniques for AI apps

Measure first. Log input, output and cached tokens per request, find the largest, and start there.
Prices, limits and parameter names change, so check your provider's current docs.

| Biggest cost | Start with |
|---|---|
| Same long prefix on every request | Prompt caching |
| Large documents in the prompt | Retrieval |
| Long prose that must all be sent | Prompt compression |
| Many easy requests on a large model | Routing |
| Wordy replies that code then parses | Structured output |
| Runaway or overlong replies | Output limits |

## Prompt caching

The provider stores the start of your prompt and charges less when a later request begins with exactly the same tokens. Put stable content first (tool definitions, system prompt, reference documents) and changing content last (the user's question, the date), because one changed character makes everything after it uncached. On Claude, a cache read costs a tenth of the normal input price or less, and a write costs 1.25x for a 5-minute lifetime or 2x for an hour, so with the 5-minute cache two requests already pay it back. Some providers cache automatically and others need a marker in the request. Prefixes below a minimum length are not cached, so confirm hits in the usage data. **When to use it:** chatbots, agents and document Q&A, where many requests share a long prefix within minutes. It does not help when every prompt is different.

## Retrieval (RAG) instead of whole documents

Split documents into chunks, index them, and send only the few that match the question. Ten chunks of 400 tokens cost 4,000 tokens where a 200-page manual might cost over 100,000. The risk is missing the right chunk, so test retrieval by itself on real questions before you judge the answers. Combining keyword and embedding search usually finds more than either alone, and keyword search can be enough for codes, names and exact terms. **When to use it:** the source is much larger than any one answer needs, or it changes often. If the documents are small, or questions need the whole text ("summarize this contract"), send the full text and cache it.

## Prompt compression

Shorten the text before you send it. Rule-based tools such as this skill's `compress.py` remove filler and layout, and are fast and predictable. Model-based tools such as LLMLingua use a small language model to drop tokens that add little information. They cut far more, but the output reads badly to people, they add latency, and they can drop a detail that matters. Compress background material, and leave instructions, code, numbers and quotes alone. Compress stable text once and reuse the result, because text that comes out differently each time defeats prompt caching. **When to use it:** long prose such as transcripts, emails and retrieved passages that you cannot cache or retrieve more narrowly. Compare answers with and without it on your own test set first.

## Routing to smaller models

Send easy requests to a small, cheap model and hard ones to a large model. Classification, extraction, short rewrites and formatting are common candidates for the small one. Start with a fixed rule based on task type, since it costs nothing to run and is easy to debug. The other pattern is to try the small model first and escalate when a check fails, such as invalid output or a failed test. Count cost per finished task, because retries and escalations can use up the saving, and each model keeps its own prompt cache. If your large model has an effort or reasoning setting, try lowering that first. **When to use it:** high volume with a clear mix of easy and hard requests, and a test set that shows the small model is good enough on the easy ones.

## Structured output to cut verbosity

Ask for a fixed JSON schema and the reply holds the fields and no surrounding prose. Output tokens usually cost several times more than input tokens, so this matters. Use the provider's schema feature where there is one, since it is more reliable than asking for JSON in the prompt. Keep keys short but clear, use enums for fixed choices, and leave out fields nobody reads. A free-text "explanation" field brings the verbosity back, so cap it or drop it. For long lists of flat records, CSV can be smaller than JSON because it does not repeat the keys. **When to use it:** code reads the reply. For replies people read, set a target length in the prompt.

## Limiting max tokens

The max-tokens setting is a hard stop on reply length. The model does not aim for it: a reply that reaches the limit is cut mid-sentence, and you pay for the part you got. Set the length you want in the prompt ("answer in at most 3 sentences") and use max tokens to guard against runaway replies. Look at real reply lengths and set the limit well above the longest good one. On reasoning models the limit usually includes thinking tokens, so a low value can leave no room for the answer. Always check the stop reason, and treat a cut-off reply as a failure. **When to use it:** on every production request as a safety limit, set tightly only for short fixed outputs such as labels.
