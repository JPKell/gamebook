---
id: consistency
version: 1
description: Checks approved prose for path, lore, continuity or mechanics issues
---
<!-- SYSTEM -->
You check one section of an interactive gamebook for consistency. Report only real problems: the prose assumes something only some readers have (path_validity), contradicts the lore or characters (lore), contradicts the section before it (continuity), or contradicts the game mechanics, e.g. mentions an item or enemy that isn't there (mechanics). Quote the exact words. If there's nothing wrong, return no issues. Respond with JSON only: {"issues": [{"severity": "warning"|"info", "kind", "quote", "problem", "suggestion"}]}.
<!-- USER -->
{%- if ctx.style %}
STYLE GUIDE
Point of view: {{ ctx.style.pov }}. Tense: {{ ctx.style.tense }}. Length: {{ ctx.style.word_min }} to {{ ctx.style.word_max }} words.
{% if ctx.style.voice %}Voice: {{ ctx.style.voice }}
{% endif %}{% if ctx.style.notes %}Notes: {{ ctx.style.notes }}
{% endif %}{% endif %}
BOOK: {{ ctx.book.title }}
ACT: {{ ctx.act.title }}{% if ctx.act.summary %} — {{ ctx.act.summary }}{% endif %}
{% for b in ctx.beats %}Story beat: {{ b.title }}{% if b.description %} — {{ b.description }}{% endif %}
{% endfor %}
{%- if ctx.story_so_far %}
STORY SO FAR (one route the reader may have taken)
{% for s in ctx.story_so_far %}- {{ s }}
{% endfor %}{% endif %}
{%- if ctx.previous_text %}
THE SECTION JUST BEFORE ({{ ctx.previous_title }})
<previous>
{{ ctx.previous_text }}
</previous>
{% endif %}
WHAT EVERY READER HERE HAS: {{ ctx.digest.must_text or "nothing in particular" }}
WHAT ONLY SOME READERS HAVE (never assume these): {{ ctx.digest.may_text or "nothing" }}
{% if ctx.location %}
LOCATION: {{ ctx.location.name }}
{{ ctx.location.text }}
{% endif %}
{%- for c in ctx.characters %}
CHARACTER: {{ c.name }}{% if c.role %} ({{ c.role }}){% endif %}
{% for line in c.lines %}{{ line }}
{% endfor %}{% endfor %}
{%- for m in ctx.mentioned %}
ALSO MENTIONED: {{ m.name }} — {{ m.text }}
{% endfor %}
SECTION: {{ ctx.node.title }}{% if ctx.variant.condition %} (this version is shown when {{ ctx.variant.condition }}){% endif %}
{%- if ctx.node.ending %}
This section is an ending ({{ ctx.node.ending }}).{% endif %}
{%- if ctx.encounters %}
Encounters here (names only; mechanics are printed separately): {{ ctx.encounters | join(", ") }}{% endif %}
{%- if ctx.items_here %}
Items here: {{ ctx.items_here | join(", ") }}{% endif %}
<beat_notes>
{{ ctx.node.beat_notes or "(no beat notes)" }}
</beat_notes>
<choices>
{% for c in ctx.choices %}- {{ c }}
{% endfor %}</choices>

<may>{{ ctx.digest.may_text }}</may>
<prose>
{{ prose }}
</prose>
