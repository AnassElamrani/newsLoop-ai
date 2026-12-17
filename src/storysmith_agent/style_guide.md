# StorySmith visual style guide

The base rules: they apply to every reel, whatever the topic and whatever the style. They say what things MEAN
and WHEN they appear; the look itself (palette, font, glow, texture, voice) belongs to each style in styles/
(map...), which adds its own rules and settings on top. The brief picks the style.

Each rule is tagged with who applies it:
- [brief] / [research] / [storyboard] / [writer]: added to that agent's prompt on every run
- [renderer]: built into render/ (changing it means changing code)
- [voice]: built into production.py (how each beat is spoken)

New rules are written by hand: general, never naming a reel's topic, places or numbers. A rule true for every
style goes here; a rule about one look goes in that style's file.

## Story
- [writer] The reel tells one story, the brief's angle: every beat moves it forward. A true fact that does not serve the angle is cut, however interesting.
- [writer] Never a list beat: a beat that names more than 3 items of the same kind ("X includes A, B, C and D") is cut down to the one that matters, or dropped.
- [writer] One idea per beat, about one place or one group: two groups with two different facts are two beats, or one beat that contrasts them.
- [writer] The aha beat is the surprise the angle promised, said plainly, and it names the places it is about so the map can show it.
- [writer] The structure is never said aloud: no "the aha", "the takeaway", "the hook", "the lesson is".
- [brief] Read the idea literally first: the questions its own words ask are the key questions. An angle may sharpen them, never swap them for other ones.
- [writer] When people, goods or a practice move, say where from and where to by place name ("from one region, across a desert, to a country"), not only who moved: the map can only draw a journey between places it hears.
- [writer] The hook opens on a concrete fact, image or contrast the viewer did not expect, never on a vague rhetorical question ("what might it become?").
- [writer] The outro's takeaway is a specific conclusion the reel earned, never a vague summary ("it keeps evolving", "it carries its roots forward"). Its closing question is about this reel's subject, never a generic "have you seen...?".

## Color
- [renderer] The accent color means one thing: the reel's subject. Only the subject gets the accent fill and the strongest emphasis, in every scene, from start to end.
- [renderer] Other named countries get a muted fill with a light outline, never the accent. Each gets its own muted hue, kept all reel long: two areas on screen must never look alike (above all a neighbour and a disputed territory).
- [renderer] A continent named as context (next to a smaller place inside it) gets an outline or a light tint only, never a full fill.
- [renderer] A continent the beat is about (the reel's subject, or the only kind of place the beat names) is lit as a whole, all its countries together, over the area people call by its name (European Russia, not Siberia; no territories overseas); never just its label.
- [renderer] When the beat names countries inside a continent or region that is the subject, those countries stand out and the rest of it steps back to a quiet tint.
- [renderer] Water is always the same water color, every time water is mentioned.
- [renderer] Two shades of the same hue on screen at once look like a mistake: use clearly different levels or one color.
- [renderer] Neighbouring highlighted countries always keep a visible border between them.
- [storyboard] A reel about a relationship between places (a conflict, a rivalry, a comparison, trade partners) has no single subject: name its 2-3 main sides as parties instead.
- [renderer] Each party gets its own color for the whole reel: distinct hues of equal strength, so no side looks like the hero. The accent stays reserved for a single subject.
- [renderer] A place gets its color only when the narrator first says it, in sync with the caption, never before. Once introduced, the subject, parties and disputed territories keep their color for the rest of the reel.
- [storyboard] A territory whose status is disputed or special is marked as disputed, never colored as belonging to one side.
- [renderer] Disputed territories are drawn hatched with a dashed outline in a neutral color.
- [renderer] The disputed hatching contrasts with every fill it crosses (light lines on dark fills), so a disputed territory inside a side's color still reads as disputed.
- [renderer] On contested topics, colors never suggest who owns a territory or who is right.
- [renderer] Parties have equal visual weight: a party much larger on screen gets a lighter fill (its outline stays strong), so the biggest area never dominates the frame.
- [renderer] One warning color, with one meaning: a border or tie the narration says is closed, cut or contested.

## Map accuracy
- [writer] Say exactly where it happens: the town, the province or the border area, not only the country ("in the Donetsk region", "on the border between Sudan and Chad"). The map can only go where the narration names.
- [storyboard] A precise place the narration names (a town, a province, a border between two countries) is a place of its own in that scene, and every pin about it (an event, a toll, an icon, a stamp) goes on it, never on its country.
- [renderer] When a scene names a precise place inside the country it is about (a town, a province, a border), the shot is centered on that place with a few hundred kilometers around it, the country partly in view; a pin written on the country goes to that place.
- [writer] Numbers, years and dates are written with digits in the narration, so the screen shows them as numbers; only centuries and eras stay in words.
- [renderer] Dates on screen are numbers, never spelled out: a year the narration still spelled out is converted, a century is shown as "12th century".
- [renderer] A date is shown in one place only: right after the chapter tag, the date the scene is at (the latest one the narrator said in this scene, never one from an earlier scene). Never on pins, stamps or map labels; a card made of dates (a timeline) is the one exception.
- [renderer] Time has a clock: when the narration says how long something lasted or how far in time it jumps ("for 2 hours", "more than 12 hours", "3 months ago", "the next day", "let's go back in time"), a small clock slides in at the top right, under the chapter tag, as the words are said. Its hands spin (more turns for a longer time; backward, in the accent color, for "ago" and going back) with the words beside it as said, in digits. One clock at a time, gone after about 2.5 seconds. A date ("in 1994", "the 16th century") is not a duration: it goes beside the chapter tag, and a jump back to it gets the clock without words.
- [renderer] A count out of a whole is drawn, never only said: when the narration gives how many out of how many ("3 of the 200 seats", "53 seats and 48 in the 120-seat Knesset", "143 of 193 countries", "143 in favor, 5 against and 12 abstentions", "300 votes to 250"), a chart rises at the bottom of the map area as the numbers are said: a parliament half circle for seats (the dashed middle line is the majority), a grid of dots for votes, countries or members. Every dot comes in, then the counted ones light up, one color per group (in favor in the accent, against teal, abstentions grey), the numbers above in the same colors, with their words when the narration names the sides. Over 2,000, it is drawn per hundred. One chart at a time, for about 4 seconds; a date ("October 27") is never a count.
- [renderer] Focus follows the narration: when a scene is about a city or region and does not name the subject itself, the subject steps back to a quiet tint with a thin outline and the place being talked about gets the stronger marker.
- [renderer] Islands and territories take the color of the country they belong to, never the subject's.
- [renderer] A disputed territory is one complete shape, coast included, and no other shape covers any part of it. The map follows one convention on purpose, everywhere in the reel (Western Sahara is part of Morocco); the convention is applied, never written on screen: no separate shape, label or chapter heading for it, the map lights and names Morocco.
- [renderer] Highlighted shapes use the same detail level as the base map; close-ups use the most detailed shapes available.
- [renderer] When a scene is about water near the subject (a strait, a coast, a sea), light the part of the water near the subject, not the far part of the sea.
- [storyboard] A place that only names an agreement, a meeting, a plan or a source (an accord named after a city, a country's proposal) is not where the story happens: the map shows the places it is about.
- [storyboard] A beat is shown by what it does, with the most specific visual that fits: words someone said are a quote, an agreement and what it does a document, actors responding differently reactions, a number before and after a change, a claim and what contradicts it a claim check, a ranked list a ranking. A plain text card only when none fits.
- [renderer] A claim and what contradicts it are shown with the same weight: the reel reports both, it never stamps a claim true or false.
- [storyboard] A side named by its people (the Palestinians, the Moroccans) is that people's place: it is a party like any other, never dropped.
- [storyboard] A narrow gap (a strait, a channel) is shown in a real close-up where the opening is visible, with a measuring line across it when the narration gives its size.
- [writer] Regions are named the way a map draws them: a country, a continent, or a common region name (the Middle East, North Africa, Southeast Asia, Latin America). A source's own grouping or label is reworded into those.
- [storyboard] A beat that names a region shows that region lit on the map, never an empty globe or a text card: when the region cannot be drawn, show the countries the beat names in it.
- [renderer] A named region (a group of countries) is lit as all its countries in one muted color, kept all reel long, and labelled like a continent at its center. A country named on its own inside it keeps its own color.

## Framing and scale
- [renderer] Whenever the subject is in a scene, it fills a third to a half of the frame width, unless the scene names a precise place inside it (then the shot centers on that place). Large context (oceans, seas, a continent named next to a smaller place) never pulls the camera out on its own; but a continent the beat is about is framed whole, filling the frame, never zoomed in on its label.
- [renderer] A city alone is never shown on blank land: it is framed with a few hundred kilometers around it, centered on the city.
- [renderer] Crop tight: the story's places fill the map area between the title and the captions; nothing the story is not about widens the shot.
- [renderer] When a beat points at a city inside a place the reel already showed, the camera moves in on the city; the surrounding place stays partly in view.
- [renderer] Every color comes from the reel's theme (themes/<name>.md): the map, the cards, the counts and the captions share one palette, and no drawing uses a color of its own. A new visual is checked in a light and a dark theme.
- [renderer] An icon has no line to its place: it sits on the place, or as close to it as the other labels allow, so its position alone says where it belongs.
- [renderer] A city the beat is about is spotlighted, never only a dot: the map dims softly around it, and its built-up area is outlined when the data knows it and the camera is close enough for the shape to read; a town with no known area keeps a round spotlight. No spotlight on a globe-wide shot, or when a beat names more than three cities.
- [renderer] Two scenes in a row never use the same shot: when a beat adds no new place, the camera moves in on what it names.
- [renderer] The whole-world view on a globe is centered between the chapter title and the captions, and never touches the caption box.
- [renderer] A shape large enough on screen holds its own label inside it. Smaller shapes get their label next to them, with a short leader line, never covering them.
- [renderer] A place out of the frame has no label: a name is never pinned against the screen edge.
- [renderer] At most 5 place names on one map shot. The places the beat names are always labelled first; a side or disputed place the beat does not name keeps its color, and its name only where there is room, never in a cluster of labels.
- [renderer] Continent labels sit at the continent's visual center.

## Labels
- [renderer] Background detail, as on a printed atlas, but only what the story needs: unnamed countries in small letter-spaced capitals, always; capitals and big cities as small dots inside the story's countries (the subject, the sides, the countries it names), their names never running onto another story country's shape, and, only when the camera is close (a region, not a continent), a few more around them (at most 4, the biggest first, a little quieter); rivers and lakes only when the reel talks about rivers or fresh water (a dam, a flood, irrigation); mountain relief and range names only when it talks about mountains or terrain; sea and ocean names only when it talks about the sea (a navy, ships, ports, a strait, a blockade). The closer the camera, the more appears.
- [renderer] Background detail is always quieter than the story: smaller, lower contrast, under the story's shapes and labels, and a background name is simply left out where it would cover anything else. City names carry a soft halo in the land color, so they read on a colored country or across an outline.
- [renderer] One label style per kind of place (countries, water, continents, cities), used throughout the reel.
- [renderer] Every name on the map is the one an English-speaking viewer knows (Copenhagen, not København; Mecca, not Makkah), and the current one when a place was renamed.
- [renderer] A place keeps the same name on screen for the whole reel (the first name the narrator used).
- [storyboard] The chapter heading names what the whole beat is about: when a beat covers two groups or places, it names the one the beat lands on, never only the first.
- [renderer] One note per place at a time (stamp, actor, dated event): when the narration says something new about a place, the previous note there fades out. A succession at one place is shown as one replacing the other, never side by side.
- [renderer] When a scene is about a place inside the subject, the subject's name steps back with its fill; the place being talked about is the one labelled.
- [storyboard] A note says something once: the same words are never pinned to two places in one scene, and a note never repeats the chapter heading (the heading already says it, bigger).
- [storyboard] Every label reads as a complete meaning on its own, to a viewer who sees only the label: a fragment that needs the rest of its sentence (a verb without its subject, "reaches people") is left out rather than shown.
- [storyboard] The reel's topic, when it is not a place (a tradition, a music, a technology, an idea), is never pinned on the map as a label or an actor: it is the reel's title, and the map shows where it happens. Actors are groups of people who act.
- [renderer] A stamp pushed away from its place keeps a thin line to it: a note never floats free.
- [renderer] A main actor that is not a place (a movement, an organization) is always visible when it matters: as a chip, and pinned on the map where the narration says it acts.

## Motion
- [renderer] Once introduced, the subject never disappears between scenes: it stays lit and the camera moves around it.
- [renderer] Every scene keeps moving: a slow continuous push-in or drift, never a still frame.
- [renderer] Labels pop in with a small scale overshoot the moment they are said.
- [storyboard] When the narration follows a coast or border ("trace", "along the coast"), draw that outline as it is said.
- [storyboard] When the narration says something passes or flows between places (water through a strait, trade, migration), show moving flow lines.
- [storyboard] A journey the narration tells (people carried, crossing, migrating, spreading) is a route from where it starts to where it ends, even when the movers are named by their people rather than their place: a people named after a place starts from that place. When only the crossing is named (a desert, a sea), the route still starts from the movers' place.
- [storyboard] A route is drawn only for a movement the narration says. Places listed together, or linked by "and", never get a route between them.
- [storyboard] When the narration says places meet or connect at the subject (a crossroads, a bridge), show them pointing or flowing toward the subject.
- [storyboard] Every scene shows something new. A map scene that repeats the previous places must add a border, route, stamp, actor, trace or measure from the beat; otherwise use the visual the beat's words call for (dates: timeline, two positions: compare).
- [storyboard] Each chapter shows its own idea: a border the beat talks about lights up, a tie that is cut snaps, a status the beat states becomes a stamp on its place.
- [renderer] Map scenes change with one continuous camera move (zoom from the whole world into the region), never a crossfade.
- [renderer] The chapter tag enters with one strong move (it slides in from the edge), not a fade at the same time as the background changes. The move lasts about 6 frames, so a paused frame never shows half of it.

## Layout (vertical phone video)
- [renderer] No small header text at the very top: the platform's top bar covers it.
- [renderer] No progress bar and no big centered title: the chapter is a small tag in the top left corner (a live accent dot and the heading in capitals, on a dark pill), around y 220 or lower.
- [renderer] The top and the bottom of the picture fade to dark: the chapter tag and the captions always read on a calm background, and the map melts into the platform's bars.
- [renderer] Captions: the whole line in the text color, the current word in the accent color, no dimmed words. No box behind them: the words sit on the dark bottom fade with a soft shadow, their lower edge fixed around y 1810, low on the screen, growing upward with more lines.
- [renderer] Captions are medium weight, not bold, and smaller than the map's labels feel: the map stays the main thing on screen. Lines are balanced in width, never one word alone on a line.
- [renderer] Captions break only at the end of a sentence or full clause, never right before a negation or right after a word that needs the next one: any single caption, screenshotted alone, must not mean something else.
- [renderer] No empty bottom: the map runs behind the captions down to the bottom of the screen.
- [renderer] No border or frame around the picture: the map runs edge to edge.
- [renderer] A reel that uses maps never drops its look: a card scene sits over the nearest map shot, dimmed and still drifting, centered between the chapter heading and the captions.
- [renderer] No ghost text on cards: a key line comes in with its beat, its highlighted words lit as they are said; sides, points and steps appear when said, only their empty panels show before; a cause and its effect come in with their panels, never as empty boxes.
- [renderer] A card scene (timeline, comparison, statement) is always drawn in the main area: the date rail or the map behind it never stands in for it.
- [renderer] No legend: colors and labels on the map say who is who; nothing under the captions repeats them.
- [renderer] Nothing dark crosses the caption box or the question card: a style's texture or vignette stays under them.

## Closing
- [writer] The outro is a closing, not one more fact: no new information. It answers the hook's question in one plain line (the takeaway), then ends the reel with one open question to the viewer.
- [writer] The closing question is something viewers can answer from their own view or experience; on contested topics it never asks who is right or takes a side. Never end on a date, a procedure or "in conclusion".
- [voice] The outro is spoken slower and warmer than the rest, with a short pause before the closing question, asked as a real question.
- [renderer] A reel that used maps closes on the whole world: the camera pulls back from the last shot to the world view it opened on (a bookend of the opening), the sides keeping their colors.
- [renderer] A closing beat that is a card (a timeline, a statement) is drawn over the dimmed closing map, without the map's labels, until the question replaces it.
- [renderer] The closing question replaces the captions: large, centered over the dimmed world view, readable in full from its entrance with the word being said lit in the accent (unsaid words are never dimmed), and it stays on screen a few seconds after the narration ends.

## Hero shots
- [storyboard] For a place, plan the shots people would share: a close-up of its most distinctive feature (a strait, a border, a coast), and a shot showing what surrounds it, with the subject lit in the middle.
- [renderer] A reel's first map opens with an establishing shot of the whole world, then one continuous move down into the region (about 4 seconds in all): the Earth turns toward the region, the spin slowing into the zoom.
- [renderer] The first frame already shows the title in place and the whole world with the story's region in view, its main shapes outlined, with no fade from black; their colors arrive with the first word that names them, even while still zoomed out.
- [storyboard] Prefer specific places that can be zoomed into (a strait, a city) over a whole ocean when the narration names both.
