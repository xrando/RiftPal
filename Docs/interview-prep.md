# Interview preparation

## A concise project explanation

“I built RiftPal to answer Riftbound rules questions from official documents. An ingestion job discovers the current rulebooks, parses them into rule-level chunks, embeds those chunks with Voyage, and stores them in Chroma. At query time, the same embedding model finds five relevant chunks and Gemini answers from those excerpts with citations. Streamlit displays the answer and source text. I used this project to learn how source freshness, chunk boundaries, retrieval quality, and answer grounding interact.”

## Questions to rehearse

**Why RAG instead of fine-tuning?** The rulebooks change, and the app must show which current rule supports an answer. Re-indexing external knowledge is simpler than retraining; it still requires freshness checks and evaluation.

**Why split at rule headings?** Rule numbers provide natural semantic boundaries and citation labels. Keeping subclauses with their parent helps the model see conditions and exceptions. The tradeoff is variable chunk length; oversized rules may need a second-level split with parent metadata.

**Why use one embedding model for indexing and querying?** Both sides must occupy the same vector space. If the model or its dimensions change, build a new index and switch versions only after validation.

**What does top-5 similarity miss?** Exact rule numbers and rare terms may be under-ranked, while semantically similar but irrelevant chunks can appear. Evaluate retrieval separately, then test lexical-plus-vector search and reranking against a fixed baseline.

**Does the UI have conversational memory?** It displays previous turns, but only the latest question reaches `build_chain()`'s `run` function. A follow-up such as “What about in tournaments?” may lack context. A production design would rewrite or resolve follow-ups with bounded conversation state and test cross-turn grounding.

**How trustworthy are citations?** The prompt requests them, and the UI shows retrieved passages, but there is no programmatic support check. A plausible citation can still be wrong. Validate cited IDs against retrieved IDs and inspect whether the cited text actually supports each claim.

**What happens when the source PDF changes?** Ingestion compares URLs; indexing skips existing positional chunk IDs. A changed document at the same URL can be missed, and changed text under an old ID can retain a stale vector. Content hashes, versioned indices, and an atomic switch address this.

**Why did indexing hit rate limits?** The implementation limits each request to roughly 8,000 estimated tokens and sends requests 21 seconds apart. Several such requests can exceed a 10,000-token rolling minute allowance even though each request is individually below it. A scheduler must track both requests and tokens over the provider's window.

**What would you measure?** Separate retrieval recall@5, answer correctness, groundedness, citation validity, and correct abstention. Also track p50/p95 latency, 429/5xx rates, token use, cost, index age, and index completeness.

## Whiteboard exercise

Draw two paths: an offline source-to-index path and an online question-to-answer path. Mark the version boundary between them. Then walk through an updated PDF: detect the change, validate extraction, build a complete new index, run regression evaluations, switch traffic, and retain the old index for rollback. This demonstrates why a working demo and a reliable service need different controls.

## Terms worth defining clearly

- **Chunk:** the text unit indexed and retrieved; here, usually one top-level rule.
- **Embedding:** a numeric representation used for semantic similarity.
- **Retriever:** the component selecting evidence for a question.
- **Grounding:** whether answer claims follow from retrieved evidence.
- **Abstention:** declining when the available evidence is insufficient.
- **Recall@k:** fraction of questions whose expected evidence appears in the top `k` results.
