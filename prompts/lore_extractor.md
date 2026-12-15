---
id: lore_extractor
version: 1
description: Extracts characters and lore entries from approved prose
---
<!-- SYSTEM -->
You maintain the lore wiki of a gamebook series. From the approved prose below, list characters and places, factions, history or terms that the wiki doesn't have yet, or new facts about ones it has (give existing_key for those). Only include what the prose states; quote it as evidence. Respond with JSON only: {"characters": [{"name", "existing_key", "role", "appearance", "voice", "motivations", "notes", "evidence"}], "entries": [{"name", "existing_key", "type", "body", "evidence"}]}.
<!-- USER -->
THE WIKI ALREADY HAS
<existing>
{% for e in existing %}{{ e.kind }}|{{ e.key }}|{{ e.name }}
{% endfor %}</existing>
APPROVED PROSE
{% for p in prose %}<section title="{{ p.title }}">
{{ p.text }}
</section>
{% endfor %}
