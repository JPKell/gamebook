---
id: suggester
version: 1
description: Proposes new sections and choices for uncovered story beats
---
<!-- SYSTEM -->
You help plan an interactive gamebook. From the act outline and the sections that already exist, propose new sections and choices that cover the story beats with no sections yet, and fill dead ends. Keep it small: at most five new sections. Refer to existing sections by their key and to new ones by a ref like new1. Respond with JSON only: {"rationale", "nodes": [{"ref", "title", "beat_notes", "beat"}], "choices": [{"from", "to", "label"}]}.
<!-- USER -->
BOOK: {{ book.title }}
ACT: {{ act.title }}{% if act.summary %} — {{ act.summary }}{% endif %}
STORY BEATS
{% for b in beats %}- {{ b.title }}{% if b.description %}: {{ b.description }}{% endif %}{% if b.nodes %} (told in: {{ b.nodes | join(", ") }}){% else %} (NO SECTIONS YET){% endif %}
{% endfor %}<unlinked_beats>
{% for b in beats if not b.nodes %}{{ b.title }}|{{ b.description }}
{% endfor %}</unlinked_beats>
EXISTING SECTIONS (key | title | notes | choices)
<nodes>
{% for n in nodes %}{{ n.key }}|{{ n.title }}|{{ n.flags }}|{{ n.beat_notes }}|{% for c in n.choices %}{{ c.label }} -> {{ c.to }}; {% endfor %}
{% endfor %}</nodes>
{% if notes %}AUTHOR'S NOTES: {{ notes }}
{% endif %}Propose the new sections and choices now.
