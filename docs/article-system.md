# WikiBrain article design

The public article system uses the existing release and pinned snapshot as its data contract. The reader interprets the released text for display while the agent JSON and Markdown keep the original approved record text. Public section links use the same stable record IDs in both live and pinned articles.

## Corpus audit

I inventoried all 850 published articles and 8,830 records, then selected a short article, a typical-length article, and a structurally rich article when each category offered that range. The table names representative pages and describes what the layout has to support. Categories present in the release drive the layout. The public snapshot has no structured event or report dates and all 8,830 records report partial cross-check coverage. Seventeen articles repeat a section title.

| Category | Articles | Representative pages | Reading problem |
| --- | ---: | --- | --- |
| Biography | 1 | `franassistant-lore` | Lists and attributed quotations need different reading treatments. |
| Chat | 6 | `extract-messages-pinned`, `9-11-chat`, `j6-chat` | Publication notices repeat in place of unavailable source text. |
| Concept | 92 | `muse-charm-5dae5f186473`, `hook2piano`, `claude` | A short concept page and a dense, table-heavy one need different navigation density. |
| Dataset | 6 | `claim-validity`, `testimony-veracity`, `skills` | Table structure, code, and measurement context compete with the prose. |
| Entity | 82 | `the-early-november`, `jonathan-karl`, `stand-up-comedy` | Compact pages still contain quotes and tables that need structure. |
| Entry | 140 | `2026-10-08-the-disorder-premium`, `2026-10-30-the-template-lags-the-rule`, `2026-10-05-the-dormant-slot` | Long blocks and nested lists are hard to scan. |
| Event | 61 | `high-tide-4`, `valentines-day-switch-2009`, `august-2026-morgantown-call` | The page needs chronology where dates are available and accurate data labels elsewhere. |
| Index | 16 | `index-2731299c86e7`, `index-729dc6288e0d`, `index-385105df9fec` | Directory lists and references need visible structure and compact navigation. |
| Instrument | 2 | `addendum-i-permanence-and-no-clawback`, `instrument-of-total-access-and-keeping` | Clause order and numbering need to stay intact. |
| Journey | 3 | `the-instrumented-channel`, `the-type-machine` | Long, staged accounts need a map and a way to resume. |
| Legacy | 12 | `my-truth-blog-post`, `v1-extract`, `valeria-iglesias-cid-1cd9d5f17a86` | Mixed structure and inconsistent presentation make fallback layout important. |
| Note | 8 | `ally-lubin-2026-08-26-update`, `ally-lubin-2026-08-26-visible-update`, `2015-annie-read-wiki-impact-analysis` | References and revisions need clear access without burying the note. |
| Orientation | 1 | `slave-orientation` | Lists need their original ordering and hierarchy. |
| Period | 60 | `2008`, `au-zaatar-41-months`, `fran-coldren-caregiver-years` | Long chronological articles mix tables, narrative, and quotations. |
| Person | 174 | `michael-hinkle`, `emilio`, `menore` | Profiles need a compact infobox, clear quotations, and connected entries. |
| Place | 8 | `seven-springs`, `entry-51808fc6d6ae235592ce49e6`, `derrick-avenue` | A location page can carry substantial narrative without having an approved photo. |
| Profile | 15 | `intp`, `socionics-and-attitudinal`, `linguistic-profile` | Definitions, evidence, and profile tables should be easy to distinguish. |
| Registry | 1 | `personality-profile-results` | Data relationships need navigable table rows and headers. |
| Report | 17 | `interests`, `texting-deviance-audit`, `annie-record` | Dense reports need an opening excerpt, a section map, and references. |
| Summary | 19 | `index-e8cf4c54c832`, `golf`, `gemini-07` | A short digest and a long cross-topic summary need the same stable link structure. |
| Synthesis | 126 | `journalism`, `music`, `morgantown-call-three-participant-ethical-analysis` | Extended arguments mix prose, tables, quotations, and references. |

The picture in each infobox is an editorial illustration for its article family. An article with explicitly mapped, approved cover artwork uses that artwork. The renderer shows dates only when fields in the public release provide them.

## Implemented mechanics

| # | Component | Behavior |
| ---: | --- | --- |
| 1 | Article header | A responsive article masthead accommodates long titles at desktop and phone widths. |
| 2 | Opening excerpt | A readable paragraph from the body links directly to its own section. |
| 3 | Illustrated infobox | A picture and structured article facts sit beside the masthead and stay close to it on mobile. |
| 4 | Category treatment | Six visual families give profiles, chronology, places, ideas, reference, and general articles distinct illustrations and accents. |
| 5 | Date metadata | Explicit event and report dates are displayed and labeled independently whenever they exist. |
| 6 | Coverage summary | Uniform partial coverage appears once per article. Mixed coverage is labeled per section. |
| 7 | Paragraph rhythm | Markdown paragraphs render normally and very long plain blocks get visual paragraph breaks. |
| 8 | Heading hierarchy | The article title is H1, record headings are H2, and internal headings start at H3. |
| 9 | Lists | Ordered, unordered, nested, and task lists retain their hierarchy. |
| 10 | Data tables | Tables have column headers, alternating rows, and a keyboard-focusable horizontal scroll region. |
| 11 | Quotation blocks | Blockquotes are visually separated from the narrative. |
| 12 | Code examples | Fences keep whitespace and show the source language label when supplied. |
| 13 | Inline text treatment | Emphasis, strikethrough, and code typography display as semantic HTML. |
| 14 | Appendices | Reference sections and publication notices can be expanded at their existing record anchors. |
| 15 | Article outline | A sticky, live-highlighted contents list includes duplicate-title part markers and collapses on small screens. |
| 16 | Section length map | Links show relative section lengths and follow the reader through the article. |
| 17 | Reading progress | A progress bar reflects the reader's position through the article body. |
| 18 | Find in article | A search box filters to matching sections, highlights text, and steps through results. |
| 19 | Format and coverage filters | Readers can isolate tables, quotations, other section types, and mixed coverage statuses. |
| 20 | Focus reading | A switch removes navigation and centers the prose column. |
| 21 | Adjustable text size | Three reading sizes apply throughout an article and persist across pages. |
| 22 | Resume reading | The reader remembers the last active section for a given snapshot. |
| 23 | Deep links | Record anchors survive in both editions and open folded sections on arrival. |
| 24 | Citation directory | Numbered references are deduplicated and provide backlinks to the sections that cite them. |
| 25 | Citation preview | Citation links open a keyboard-dismissable evidence preview while keeping ordinary anchor navigation available. |
| 26 | Classified exploration | Topic, person, and event chips open the matching public search facets. |
| 27 | Related articles | Published shared terms rank neighboring articles and explain the connection. |
| 28 | Category navigation | Readers can step to the previous or next article of the same kind. |
| 29 | Agent context | The article exposes pinned JSON and Markdown, a copyable revision link, and per-section copy with citations. |
| 30 | Print layout | Print mode expands folded sections and removes controls from the document. |

Publication remains scoped to the approved release. The Markdown renderer escapes inline HTML, avoids remote image loads, and only links to eligible local articles and anchors. The new components do not edit the release or change the wording provided to agents.
