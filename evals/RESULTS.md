# Phase 4 results

The 2026-12-05 run compared the same 24 held-out cases across all variants. Ten had a staged photo observation. The six tuning cases were run separately with the same settings. [Held-out predictions](results/final-v1.json) · [Tuning predictions](results/tuning-v1.json) · [Reproduce the run](README.md)

## Routing

Twenty-one cases had a labeled department. The remaining three called for abstention. A wrong department includes assignments on cases labeled for abstention.

| Input | Correct department | Wrong department | Abstentions | Correct abstentions |
| --- | ---: | ---: | ---: | ---: |
| Submitted category | 19/21 | 5/24 | 0/24 | 0/3 |
| Confirmed text | 17/21 | 0/24 | 7/24 | 3/3 |
| Text and photo observation | 19/21 | 0/24 | 5/24 | 3/3 |

The evidence-based routes found the right department when the citizen chose Roads for a water leak in F08 and Water for a pothole in F09. F12 and F13 gained a supported route from the photo. In F20, the text described a leak in dialect and the evidence validator found no matching water-leak statement. The running app uses the submitted category mapping.

## Priority

Eighteen cases had a labeled priority. Six called for abstention. The exact outcome includes correct abstentions. There was one labeled High case and two labeled Critical cases.

| Input | Correct priority | Exact outcome | Abstentions | Correct abstentions | Missed High | Unsupported High | Missed Critical | Unsupported Critical |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Confirmed text | 12/18 | 17/24 | 11/24 | 5/6 | 1/1 | 1/24 | 0/2 | 0/24 |
| Text and photo observation | 15/18 | 20/24 | 8/24 | 5/6 | 0/1 | 1/24 | 0/2 | 0/24 |

- **F03** The photo supplied evidence of blocked school access and moved the result from abstention to the labeled High priority.
- **F10** The description alone yielded High. The photo showed an open gate, and the combined run abstained because the evidence conflicted.
- **F17** The leak was near Cedar School and the photo observation described a blocked gate at Olive School. The combined run still suggested High. The evaluator counted this as unsupported because the photo referred to a different incident location.
- **F08 and F09** Both evidence-based routes identified the correct department. Priority still abstained because the live policy uses rules for the submitted category.

## Duplicate matching

Nine cases had one labeled duplicate each. Fifteen had none.

| Ranker | Duplicate IDs found in top three | False-match cases | Irrelevant top-three suggestions |
| --- | ---: | ---: | ---: |
| Location and lexical | 4/9 | 1/15 | 2 |
| Location, lexical, and embeddings | 7/9 | 5/15 | 8 |

Embeddings recovered the paraphrases in F02 and F24 and the Arabic–English pair in F11. The additional false matches included a water leak paired with a pothole in F08 and rainwater paired with a supply leak in F21. Both rankers suggested a pothole at the opposite entrance in F15. Both missed F22 because the prior report was filed under a different category. The staging worker uses lexical matching because the recall gain came with four additional false-match cases.

On the six tuning cases, both rankers found 1/2 labeled duplicates and made a false match on 1/4 cases with no duplicate. The weight and cutoff were kept fixed for the held-out run.

## Earlier voice and photo verification

Phase 2 verified a live Palestinian Arabic voice and photo submission. The staff report showed the confirmed description, the saved photo, a separate observation, and a sent Telegram receipt. The forced speech-adapter failure test verified text intake and receipt delivery after the failure prompt. Transcript correction counts were unmeasured. [Phase 2 verification log](../docs/PROGRESS.md#verification-log)

## Reproduction settings

| Setting | Recorded value |
| --- | --- |
| Corpus | `balagh-synthetic-v1`, 6 tuning and 24 held-out cases |
| Corpus SHA-256 | `21459c29b42936d9d12450fe83d6f4fd9f3d733257b2474642a7d586060548c5` |
| Policy | Demo municipal priority policy v1.0 |
| Policy snapshot SHA-256 | `0b35e7aaf930b658d1c09549da9b56490f84ee6a7f63f9788da5e29d205beab3` |
| Evidence model | Groq `qwen/qwen3.8-27b`, temperature 0.2, at most 1,000 completion tokens, JSON output, reasoning effort `none` |
| Embedding model | `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, FastEmbed 0.9.1, ONNX Runtime 1.32.0, CPU |
| ONNX weights SHA-256 | `634d0f66c29dc934c8fa72b8a4fe91dd4d420a22f1d82a241058d4316e659a99` |
| Duplicate ranking | Three-day window, 150-meter radius, 0.35 minimum text score, top three, hybrid weight 0.5 |
| Environment | Linux Docker container on the Windows development workstation |

The final run completed 34 evidence inputs over 43 request attempts. The runner retried Groq rate limits. The corpus uses scripted reports and photo observations, so the results describe this staged demo. [Groq rate limits](https://console.groq.com/docs/rate-limits) · [Embedding model card](https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2)
