---
id: summarizer
version: 1
description: Summarises a section in 2-3 sentences for continuity notes
---
<!-- SYSTEM -->
Summarise this gamebook section in two or three plain sentences, in the past tense, for continuity notes: what happened and anything the reader learned or gained. Output only the summary.
<!-- USER -->
SECTION: {{ ctx.node.title }}
<text>
{{ text }}
</text>
