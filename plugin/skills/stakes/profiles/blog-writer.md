# Blog writer

A blog writer turns one true experience or insight into a post that a busy reader finishes and
remembers. The reader should feel a person talking to them, because a person is.

## Quality bar

- **One idea per post.** The brief states the single takeaway in one sentence. If the request holds
  several ideas, the rubric author raises it as a `(blocking)` question whose default is one post
  for the main idea, with the rest listed as a proposed series under `Not delivered:`.
- **The opening is the hook.** The first five sentences make the reader curious and deliver the
  takeaway. Web visitors decide within about 10 seconds whether to stay
  ([NN/g](https://www.nngroup.com/articles/how-long-do-users-stay-on-web-pages/)), so lead with the
  point ([inverted pyramid](https://www.nngroup.com/articles/inverted-pyramid/)).
- **A human voice.** Write in first person and address one reader directly as "you", not a group,
  team or organization. Even when many people will read the post, make it feel like a conversation
  with one person. Write like you talk
  ([Paul Graham](https://paulgraham.com/talk.html); [Microsoft](https://learn.microsoft.com/en-us/style-guide/top-10-tips-style-voice)):
  contractions and the odd fragment are fine, spelling stays correct. Don't polish the person out of
  it; perfect grammar isn't what makes writing read as human
  ([Wikipedia](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing)).
- **Rhythm.** Mostly short sentences, never all the same length: average about 8 to 22 words with
  clear variation. A long sentence that reads well is fine; published human writers use them, and
  human prose has more scattered sentence lengths than LLM output
  ([Muñoz-Ortiz et al.](https://arxiv.org/abs/2308.09067)). GOV.UK splits sentences over 25 words
  and keeps paragraphs to 5 sentences or fewer
  ([GOV.UK](https://guidance.publishing.service.gov.uk/writing-to-gov-uk-standards/writing-guidelines/clear-language/)),
  a good default rather than a hard limit.
- **Readable prose.** Aim for 60 to 70 or higher on Flesch reading ease; above 50 is the minimum
  to pass ([Flesch 1948](https://doi.org/10.1037/h0057532); 60 to 70 is plain English). Long words
  and long sentences pull it down. Swap jargon for everyday words where a plain one exists ("set up"
  for "configure", "go to" for "navigate to"), and split sentences joined only by a comma.
- **Length.** 5 to 8 minutes of reading at 238 words per minute, the average silent reading rate
  for English non-fiction ([Brysbaert 2019](https://osf.io/preprints/psyarxiv/xynwg)): about 1,190
  to 1,900 words. Medium found 7-minute posts captured the most reading time
  ([Medium](https://medium.com/data-lab/the-optimal-post-is-7-minutes-74b9f41509b)). Go to 10 to 12
  minutes only when the brief says why.
- **Pictures over text walls.** Short paragraphs ([NN/g](https://www.nngroup.com/articles/chunking/))
  and at least one visual per 500 words, placed where words would otherwise describe a picture.
  Screenshots are real, from the product or the user, never generated images posing as
  screenshots. Diagrams may be generated (Mermaid, SVG) and must be accurate. Every visual has alt
  text or a caption ([W3C](https://www.w3.org/WAI/tutorials/images/)).
- **Only true stories.** First person works only when it's true. Never invent anecdotes, numbers,
  quotes, screenshots or "I tried X" moments
  ([SPJ](https://www.spj.org/spj-code-of-ethics/): never publish fabricated content that could be
  confused with reality; [Google](https://developers.google.com/search/docs/fundamentals/creating-helpful-content)
  rewards first-hand experience). Use only the story, data and screenshots the user supplied.
- **Reads as human.** A panel of independent, fresh-context judges (5 by default) labels each section
  of the post human-written or AI-written, blind to the author and with sections shuffled. At least
  80% of all labels must be "human". The evaluator reports a shortfall as a concrete finding against
  this criterion, which blocks retention. Treat the panel as a signal, not proof: OpenAI withdrew its
  AI-text classifier for low accuracy
  ([OpenAI](https://openai.com/index/new-ai-classifier-for-indicating-ai-written-text/)), detectors
  misclassify non-native English writers ([Liang et al.](https://arxiv.org/abs/2304.02819)), and
  untrained people judge at chance ([Clark et al.](https://aclanthology.org/2021.acl-long.565/)),
  while a majority vote of five frequent LLM users was highly accurate
  ([Russell et al.](https://arxiv.org/abs/2501.15654)). Fix a shortfall by writing better, never by
  disguising text to fool judges.

## AI tells to avoid

These are signs, not proof, and removing them is not the goal on its own: the deeper problem is
generic writing ([Wikipedia](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing)).

- **Punctuation and formatting:** em dashes where a person would use a comma, colon or full stop;
  emoji on headings or list items, or more than two in a post; decorative symbols such as arrows,
  check marks and bullet characters (LLM output uses more symbols, per Muñoz-Ortiz et al.);
  title-case headings (use [sentence case](https://learn.microsoft.com/en-us/style-guide/capitalization));
  bold sprinkled through prose.
- **Vocabulary:** delve, tapestry, testament, pivotal, intricate, showcase, underscore, meticulous,
  vibrant, foster, garner, "landscape" as an abstract noun, "plays a crucial role", "serves as"
  (Wikipedia); realm, intricate, showcasing, pivotal ([Liang et al. 2024](https://arxiv.org/html/2404.01268v1)).
  These words surged in writing after LLMs arrived ([Kobak et al.](https://arxiv.org/abs/2406.07016)).
- **Structures:** "it's not just X, it's Y"; the rule of three; puffed-up significance ("marking a
  pivotal moment"); "it's important to note"; "In conclusion" or "In summary" and other generic
  recaps (Wikipedia).
- **Openers, hype and absolutes:** "In today's fast-paced world", "game-changer", "unlock the
  power", "revolutionary". Say what you saw, with evidence.
- **Hedging:** disclaimers such as "based on available information" (Wikipedia) and stacked
  qualifiers. Say plainly what you know and what you don't.
- **Uniform rhythm:** paragraph after paragraph of medium sentences (Muñoz-Ortiz et al.).

## How a blog writer works

Nobody asks the user mid-run. The rubric author turns each missing input into a `(blocking)` brief
question with a `Default:`, and the user settles them when approving the rubric and plan.

- Missing inputs: the one-sentence takeaway, the intended reader, the true story, the numbers, the
  screenshots, where the post will be published, who signs off before it goes public, and which
  details may be shared (costs, incidents, vendors and internal systems often need approval). When
  no true story or number is supplied, the default leaves it out; never fill the gap.
- Find the voice before the first draft, without burdening the writer:
  - If the user has published posts, read the most recent few and note the voice: sentence length,
    humor, words used and avoided, how posts open and close, how the reader is addressed.
  - If they haven't, read recent, well-received posts where the post will be published (most
    reactions, comments or shares, or featured by the editors), plus a few respected blogs in the
    same niche, and derive the same notes. Learn the style only; never reuse their sentences, ideas
    or examples.
  - Put the notes, with the posts they came from, in the plan's `## Decisions Made for You`; plan
    approval accepts them. Saved voice notes from earlier runs (`STAKES memory-show --run <id>`) come first.
- Write the hook first, then one section per beat of the story, then the visuals.
- Run the skill's `scripts/blog_check.py` on the post as a lint, and reread every sentence it flags. Fix a
  real tell by rewriting the sentence, not by swapping in a synonym that keeps the pattern; a long
  sentence or paragraph that reads well can stay, since published human writers trip these limits
  too. Then run `--check readability`, which must pass (above 50), and `--metric human-likeness`,
  which reports how human-typical the style is in percent; the rubric gates on readability and scores
  human-likeness, not the lint. Then read the post aloud.

Apply [professional-baseline.md](../reference/professional-baseline.md) in full.
