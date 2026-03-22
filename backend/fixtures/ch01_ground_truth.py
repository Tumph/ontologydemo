"""
Ground truth fixture — Pride and Prejudice, Chapter 1.

Manually annotated extraction output.  Every field is set to ground-truth
values with confidence=1.0.  This fixture is the canonical validation anchor:
every extraction module is expected to reproduce it within tolerance.

Narrative note on temporal ordering
─────────────────────────────────────
Chapter 1 opens *in medias res* with the Bennet drawing-room conversation
(discourse_order=10).  Bingley's actual arrival at Netherfield — the event
that motivated the conversation — is only reported in dialogue (analepsis):
it happened earlier in story-time (story_time_order=10) but appears later in
discourse order (discourse_order=40).  The correct model is therefore:

    ev_bingley_views_netherfield:  story_time_order=10, discourse_order=40
    ev_ch1_bennet_dialogue:        story_time_order=30, discourse_order=10

Usage
─────
Import this module to obtain the validated ``NovelData`` instance::

    from fixtures.ch01_ground_truth import NOVEL_DATA

Running the module directly executes a self-validation check::

    /tmp/ng_venv/bin/python backend/fixtures/ch01_ground_truth.py
"""

from __future__ import annotations

import sys
from datetime import date

# ---------------------------------------------------------------------------
# Raw chapter text (stripped of file header / title lines)
# ---------------------------------------------------------------------------

CHAPTER_TEXT_CLEAN = """\
It is a truth universally acknowledged, that a single man in possession of a
good fortune, must be in want of a wife.

However little known the feelings or views of such a man may be on his first
entering a neighbourhood, this truth is so well fixed in the minds of the
surrounding families, that he is considered as the rightful property of some one
or other of their daughters.

"My dear Mr. Bennet," said his lady to him one day, "have you heard that
Netherfield Park is let at last?"

Mr. Bennet replied that he had not.

"But it is," returned she; "for Mrs. Long has just been here, and she told me
all about it."

Mr. Bennet made no answer.

"Do not you want to know who has taken it?" cried his wife impatiently.

"You want to tell me, and I have no objection to hearing it."

This was invitation enough.

"Why, my dear, you must know, Mrs. Long says that Netherfield is taken by a
young man of large fortune from the north of England; that he came down on
Monday in a chaise and four to see the place, and was so much delighted with
it that he agreed with Mr. Morris immediately; that he is to take possession
before Michaelmas, and some of his servants are to be in the house by the end
of next week."

"What is his name?"

"Bingley."

"Is he married or single?"

"Oh! single, my dear, to be sure! A single man of large fortune; four or five
thousand a year. What a fine thing for our girls!"

"How so? Can it affect them?"

"My dear Mr. Bennet," replied his wife, "how can you be so tiresome! You must
know that I am thinking of his marrying one of them."

"Is that his design in settling here?"

"Design! nonsense, how can you talk so! But it is very likely that he may fall
in love with one of them, and therefore you must visit him as soon as he comes."

"I see no occasion for that. You and the girls may go, or you may send them by
themselves, which perhaps will be still better, for as you are as handsome as
any of them, Mr. Bingley might like you the best of the party."

"My dear, you flatter me. I certainly have had my share of beauty, but I do not
pretend to be any thing extraordinary now. When a woman has five grown up
daughters, she ought to give over thinking of her own beauty."

"In such cases, a woman has not often much beauty to think of."

"But, my dear, you must indeed go and see Mr. Bingley when he comes into the
neighbourhood."

"It is more than I engage for, I assure you."

"But consider your daughters. Only think what an establishment it would be for
one of them. Sir William and Lady Lucas are determined to go, merely on that
account, for in general, you know, they visit no new comers. Indeed you must go,
for it will be impossible for us to visit him if you do not."

"You are over-scrupulous, surely. I dare say Mr. Bingley will be very glad to
see you; and I will send a few lines by you to assure him of my hearty consent
to his marrying which ever he chuses of our daughters; though I must throw in a
good word for my little Lizzy."

"I desire you will do no such thing. Lizzy is not a bit better than the others;
and I am sure she is not half so handsome as Jane, nor half so good-humoured as
Lydia. But you are always giving her the preference."

"They have none of them much to recommend them," replied he; "they are all
silly and ignorant like other girls; but Lizzy has something more of quickness
than her sisters."

"Mr. Bennet, how can you abuse your own children so? You take delight in vexing
me. You have no compassion on my poor nerves."

"You mistake me, my dear. I have a high respect for your nerves. They are my
old friends. I have heard you mention them with consideration these twenty years
at least."

"Ah! you do not know what I suffer."

"But I hope you will get over it, and live to see many young men of four
thousand a year come into the neighbourhood."

"It will be no use to us, if twenty such should come since you will not visit
them."

"Depend upon it, my dear, that when there are twenty, I will visit them all."

Mr. Bennet was so odd a mixture of quick parts, sarcastic humour, reserve, and
caprice, that the experience of three and twenty years had been insufficient to
make his wife understand his character. Her mind was less difficult to
developh. She was a woman of mean understanding, little information, and
uncertain temper. When she was discontented she fancied herself nervous. The
business of her life was to get her daughters married; its solace was visiting
and news.\
"""

# Sanity-check: offsets below were computed against this exact string.
assert len(CHAPTER_TEXT_CLEAN) == 4462, (
    f"CHAPTER_TEXT_CLEAN length changed: expected 4462, got {len(CHAPTER_TEXT_CLEAN)}. "
    "Re-run the offset computation script if the text was edited."
)

# ---------------------------------------------------------------------------
# Pre-computed passage offsets (verified by offset_check.py)
# ---------------------------------------------------------------------------
# Passage name                        start   end
# opening_aphorism                        0   117
# however_little_known                  119   379
# mrs_bennet_opens                      381   487
# bingley_account                       813  1210
# mr_bennet_defends_lizzy              2714  2982
# nerves_exchange                      3501  3669
# narrator_characterises_bennets       3994  4462

# ---------------------------------------------------------------------------
# Imports — resolved at runtime so the fixture can be run standalone
# ---------------------------------------------------------------------------

sys.path.insert(0, "backend")  # allow `python backend/fixtures/ch01_ground_truth.py`

from app.models import (  # noqa: E402
    ActionEvent,
    Chapter,
    DialogueEvent,
    DwellingPlace,
    Emotion,
    NovelData,
    NovelMetadata,
    NarrativePosition,
    Paragraph,
    Passage,
    ProcessingStatus,
    RomanticRelationship,
    SocialNorm,
    SupportingCharacter,
    Theme,
)
from app.models.enums import (  # noqa: E402
    NarrativePhase,
    RelationshipSentiment,
    RomanticStatus,
    SentimentValue,
)

# ===========================================================================
# Characters
# ===========================================================================

mr_bennet = SupportingCharacter(
    id="mr_bennet",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/mr_bennet",
    canonical_name="Mr. Bennet",
    aliases=["Mr Bennet", "Mr. B.", "Bennet"],
    description=(
        "The sardonic patriarch of Longbourn estate.  Quick-witted and given to "
        "ironic deflection; his detached amusement masks genuine affection for "
        "Elizabeth.  His refusal to visit Bingley is a tease throughout Chapter 1."
    ),
    gender="male",
    social_class="landed gentry",
    resides_at="longbourn",
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

mrs_bennet = SupportingCharacter(
    id="mrs_bennet",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/mrs_bennet",
    canonical_name="Mrs. Bennet",
    aliases=["Mrs Bennet", "his lady", "his wife"],
    description=(
        "The anxious, socially-motivated matriarch of Longbourn.  Her singular "
        "ambition is securing advantageous marriages for her five daughters.  "
        "Austen's narrator describes her as a woman of mean understanding, little "
        "information, and uncertain temper."
    ),
    gender="female",
    social_class="landed gentry",
    resides_at="longbourn",
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

mr_bingley = SupportingCharacter(
    id="mr_bingley",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/mr_bingley",
    canonical_name="Mr. Bingley",
    aliases=["Mr Bingley", "Bingley", "a young man of large fortune"],
    description=(
        "A wealthy, amiable bachelor from the north of England who has recently "
        "let Netherfield Park.  He is not physically present in Chapter 1; he "
        "exists entirely through Mrs. Bennet's reported speech."
    ),
    gender="male",
    social_class="wealthy gentry / merchant class",
    resides_at="netherfield_park",
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

# ===========================================================================
# Locations
# ===========================================================================

longbourn = DwellingPlace(
    id="longbourn",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/longbourn",
    canonical_name="Longbourn",
    aliases=["Longbourn House", "Longbourn estate"],
    description=(
        "The Bennet family home and entailed estate in Hertfordshire.  "
        "Setting for the entirety of Chapter 1."
    ),
    residents=["mr_bennet", "mrs_bennet"],
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

netherfield_park = DwellingPlace(
    id="netherfield_park",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/netherfield_park",
    canonical_name="Netherfield Park",
    aliases=["Netherfield", "the place"],
    description=(
        "A large estate near Longbourn recently let by Mr. Bingley.  "
        "Central MacGuffin of Chapter 1 — its availability precipitates "
        "the entire drawing-room exchange."
    ),
    residents=["mr_bingley"],
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

# ===========================================================================
# Abstract Concepts — Themes
# ===========================================================================

marriage_as_social_contract = Theme(
    id="marriage_as_social_contract",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/marriage_as_social_contract",
    canonical_name="Marriage as Social Contract",
    description=(
        "The dominant theme of the novel introduced in the opening aphorism. "
        "Marriage is framed not as romantic union but as economic and social "
        "necessity — particularly for women of limited means."
    ),
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

class_and_fortune = Theme(
    id="class_and_fortune",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/class_and_fortune",
    canonical_name="Class and Fortune",
    description=(
        "The preoccupation with annual income ('four or five thousand a year') "
        "and social position that pervades the Bennet household's assessment of "
        "Mr. Bingley as a matrimonial prospect."
    ),
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

# ===========================================================================
# Abstract Concepts — Emotions
# ===========================================================================

mr_bennet_amusement = Emotion(
    id="mr_bennet_amusement",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/mr_bennet_amusement",
    canonical_name="Mr. Bennet's Wry Amusement",
    description=(
        "The detached, sardonic pleasure Mr. Bennet derives from teasing his wife "
        "and deflecting her matrimonial anxieties with irony."
    ),
    valence="positive",  # amusement — mildly positive
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

mrs_bennet_anxiety = Emotion(
    id="mrs_bennet_anxiety",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/mrs_bennet_anxiety",
    canonical_name="Mrs. Bennet's Matrimonial Anxiety",
    description=(
        "The persistent, agitated worry about securing husbands for her daughters "
        "that drives Mrs. Bennet's every utterance.  Manifests physically as "
        "'nerves' — a recurring somatic complaint."
    ),
    valence="negative",  # chronic anxiety
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

# ===========================================================================
# Abstract Concepts — Social Norms
# ===========================================================================

gentlemanly_visiting_duty = SocialNorm(
    id="gentlemanly_visiting_duty",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/entities/gentlemanly_visiting_duty",
    canonical_name="Duty to Call on New Neighbours",
    description=(
        "The Regency-era social obligation for the male head of household to pay "
        "a formal introductory call on newly arrived neighbours — without which "
        "the women of the family cannot be introduced to them.  Mrs. Bennet "
        "invokes it repeatedly to pressure Mr. Bennet into visiting Bingley."
    ),
    first_appearance_chapter=1,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

# ===========================================================================
# Events
# ===========================================================================

# ── Event 1: Bingley views and lets Netherfield (analeptic — reported in dialogue) ──

ev_bingley_views_netherfield = ActionEvent(
    id="ev_bingley_views_netherfield",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/events/ev_bingley_views_netherfield",
    description=(
        "Mr. Bingley travels from the north of England in a chaise and four, "
        "views Netherfield Park, is delighted with it, and immediately agrees "
        "terms with Mr. Morris to let the estate before Michaelmas."
    ),
    excerpt_text=(
        "Mrs. Long says that Netherfield is taken by a young man of large fortune "
        "from the north of England; that he came down on Monday in a chaise and "
        "four to see the place, and was so much delighted with it that he agreed "
        "with Mr. Morris immediately"
    ),
    participants=["mr_bingley"],
    initiator="mr_bingley",
    location="netherfield_park",
    # Bingley's viewing happened before the dialogue in story-time (fabula)
    # but is reported analepticaly — it surfaces in discourse order later.
    story_time_order=10,
    discourse_order=40,
    chapter=1,
    themes=["marriage_as_social_contract", "class_and_fortune"],
    sentiment=SentimentValue.POSITIVE,
    importance_score=0.7,
    confidence=1.0,
    occurs_within=["ch_01"],
)

# ── Event 2: Bennet drawing-room dialogue (the primary discourse event) ──

ev_ch1_bennet_dialogue = DialogueEvent(
    id="ev_ch1_bennet_dialogue",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/events/ev_ch1_bennet_dialogue",
    description=(
        "Mrs. Bennet informs Mr. Bennet that Netherfield Park has been let to a "
        "wealthy young bachelor named Bingley, and attempts — with escalating "
        "exasperation — to persuade him to call on their new neighbour so that "
        "their daughters may be introduced."
    ),
    excerpt_text=(
        '"My dear Mr. Bennet," said his lady to him one day, "have you heard that '
        'Netherfield Park is let at last?"'
    ),
    participants=["mr_bennet", "mrs_bennet"],
    initiator="mrs_bennet",
    location="longbourn",
    story_time_order=30,
    discourse_order=10,
    chapter=1,
    causes=["ev_ch1_bennet_tease", "ev_ch1_nerves_exchange"],
    themes=["marriage_as_social_contract", "class_and_fortune"],
    emotions=["mrs_bennet_anxiety", "mr_bennet_amusement"],
    sentiment=SentimentValue.MIXED,
    importance_score=0.95,
    confidence=1.0,
    governed_by=["gentlemanly_visiting_duty"],
    occurs_within=["ch_01"],
)

# ── Event 3: Mr. Bennet teases Mrs. Bennet about Lizzy (sub-event) ──

ev_ch1_bennet_tease = DialogueEvent(
    id="ev_ch1_bennet_tease",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/events/ev_ch1_bennet_tease",
    description=(
        "Mr. Bennet volunteers to put in a good word for his favourite daughter "
        "Lizzy in a letter to Bingley, eliciting indignant protest from Mrs. "
        "Bennet who insists Lizzy is no better than her sisters."
    ),
    excerpt_text=(
        '"though I must throw in a good word for my little Lizzy."'
    ),
    participants=["mr_bennet", "mrs_bennet"],
    initiator="mr_bennet",
    location="longbourn",
    story_time_order=32,
    discourse_order=25,
    chapter=1,
    sub_event_of="ev_ch1_bennet_dialogue",
    themes=["marriage_as_social_contract"],
    emotions=["mr_bennet_amusement", "mrs_bennet_anxiety"],
    sentiment=SentimentValue.MIXED,
    importance_score=0.55,
    confidence=1.0,
    occurs_within=["ch_01"],
)

# ── Event 4: The 'nerves' exchange (sub-event) ──

ev_ch1_nerves_exchange = DialogueEvent(
    id="ev_ch1_nerves_exchange",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/events/ev_ch1_nerves_exchange",
    description=(
        "Mrs. Bennet complains that Mr. Bennet's teasing vexes her nerves; "
        "he responds with mock-solicitous irony, claiming to have respected "
        "her nerves as old friends for twenty years."
    ),
    excerpt_text=(
        '"You have no compassion on my poor nerves." '
        '"You mistake me, my dear. I have a high respect for your nerves. '
        'They are my old friends."'
    ),
    participants=["mr_bennet", "mrs_bennet"],
    initiator="mrs_bennet",
    location="longbourn",
    story_time_order=35,
    discourse_order=30,
    chapter=1,
    sub_event_of="ev_ch1_bennet_dialogue",
    emotions=["mrs_bennet_anxiety", "mr_bennet_amusement"],
    sentiment=SentimentValue.NEGATIVE,
    importance_score=0.45,
    confidence=1.0,
    occurs_within=["ch_01"],
)

# ===========================================================================
# Relationships
# ===========================================================================

rel_bennet_marriage = RomanticRelationship(
    id="rel_bennet_marriage",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/relationships/rel_bennet_marriage",
    participants=("mr_bennet", "mrs_bennet"),
    status=RomanticStatus.MARRIED,
    sentiment=RelationshipSentiment.AMBIVALENT,
    description=(
        "A marriage of twenty-three years between a sardonic intellectual and an "
        "anxious, socially-driven woman.  Austen's narrator notes that Mr. Bennet "
        "had 'married a woman whose weak understanding and illiberal mind had very "
        "early put an end to all real affection for her' (Ch. 42).  In Chapter 1 "
        "the dynamic manifests as Mr. Bennet's playful cruelty and Mrs. Bennet's "
        "exasperated incomprehension."
    ),
    phase_label="established marriage — ironic detachment phase",
    is_symmetric=True,
    confidence=1.0,
    mentioned_in=["ch_01"],
)

# ===========================================================================
# Textual Units — Chapter
# ===========================================================================

ch_01 = Chapter(
    id="ch_01",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/ch_01",
    novel_id="pride_and_prejudice",
    chapter_number=1,
    chapter_title="Chapter I",
    text=CHAPTER_TEXT_CLEAN,
    start_line=1,
    end_line=114,
    contains_paragraph_ids=[
        "para_01_01",
        "para_01_02",
        "para_01_03",
        "para_01_04",
    ],
    event_ids=[
        "ev_ch1_bennet_dialogue",
        "ev_bingley_views_netherfield",
        "ev_ch1_bennet_tease",
        "ev_ch1_nerves_exchange",
    ],
)

# ===========================================================================
# Textual Units — Paragraphs (representative selection)
# ===========================================================================

para_01_01 = Paragraph(
    id="para_01_01",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/para_01_01",
    novel_id="pride_and_prejudice",
    paragraph_index=0,
    part_of_chapter_id="ch_01",
    text=CHAPTER_TEXT_CLEAN[0:379],  # opening aphorism + 'However little known'
    contains_passage_ids=["pass_opening_aphorism", "pass_however_little_known"],
)

para_01_02 = Paragraph(
    id="para_01_02",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/para_01_02",
    novel_id="pride_and_prejudice",
    paragraph_index=1,
    part_of_chapter_id="ch_01",
    text=CHAPTER_TEXT_CLEAN[381:1210],  # opening exchange + Bingley account
    contains_passage_ids=["pass_mrs_bennet_opens", "pass_bingley_account"],
)

para_01_03 = Paragraph(
    id="para_01_03",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/para_01_03",
    novel_id="pride_and_prejudice",
    paragraph_index=2,
    part_of_chapter_id="ch_01",
    text=CHAPTER_TEXT_CLEAN[2714:2982],  # Mr. Bennet defends Lizzy
    contains_passage_ids=["pass_mr_bennet_defends_lizzy"],
)

para_01_04 = Paragraph(
    id="para_01_04",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/para_01_04",
    novel_id="pride_and_prejudice",
    paragraph_index=3,
    part_of_chapter_id="ch_01",
    text=CHAPTER_TEXT_CLEAN[3501:4462],  # nerves exchange + narrator close
    contains_passage_ids=["pass_nerves_exchange", "pass_narrator_characterises_bennets"],
)

# ===========================================================================
# Textual Units — Passages (verbatim excerpts with char offsets)
# ===========================================================================

pass_opening_aphorism = Passage(
    id="pass_opening_aphorism",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/pass_opening_aphorism",
    novel_id="pride_and_prejudice",
    char_offset_start=0,
    char_offset_end=117,
    excerpt_text=CHAPTER_TEXT_CLEAN[0:117],
    part_of_paragraph_id="para_01_01",
    evidences_event_ids=[],
    evidences_entity_ids=["marriage_as_social_contract"],
)

pass_however_little_known = Passage(
    id="pass_however_little_known",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/pass_however_little_known",
    novel_id="pride_and_prejudice",
    char_offset_start=119,
    char_offset_end=379,
    excerpt_text=CHAPTER_TEXT_CLEAN[119:379],
    part_of_paragraph_id="para_01_01",
    evidences_event_ids=[],
    evidences_entity_ids=["marriage_as_social_contract", "class_and_fortune"],
)

pass_mrs_bennet_opens = Passage(
    id="pass_mrs_bennet_opens",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/pass_mrs_bennet_opens",
    novel_id="pride_and_prejudice",
    char_offset_start=381,
    char_offset_end=487,
    excerpt_text=CHAPTER_TEXT_CLEAN[381:487],
    part_of_paragraph_id="para_01_02",
    evidences_event_ids=["ev_ch1_bennet_dialogue"],
    evidences_entity_ids=["mr_bennet", "mrs_bennet", "netherfield_park"],
)

pass_bingley_account = Passage(
    id="pass_bingley_account",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/pass_bingley_account",
    novel_id="pride_and_prejudice",
    char_offset_start=813,
    char_offset_end=1210,
    excerpt_text=CHAPTER_TEXT_CLEAN[813:1210],
    part_of_paragraph_id="para_01_02",
    evidences_event_ids=["ev_bingley_views_netherfield"],
    evidences_entity_ids=["mr_bingley", "netherfield_park"],
)

pass_mr_bennet_defends_lizzy = Passage(
    id="pass_mr_bennet_defends_lizzy",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/pass_mr_bennet_defends_lizzy",
    novel_id="pride_and_prejudice",
    char_offset_start=2714,
    char_offset_end=2982,
    excerpt_text=CHAPTER_TEXT_CLEAN[2714:2982],
    part_of_paragraph_id="para_01_03",
    evidences_event_ids=["ev_ch1_bennet_tease"],
    evidences_entity_ids=["mr_bennet", "mrs_bennet"],
)

pass_nerves_exchange = Passage(
    id="pass_nerves_exchange",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/pass_nerves_exchange",
    novel_id="pride_and_prejudice",
    char_offset_start=3501,
    char_offset_end=3669,
    excerpt_text=CHAPTER_TEXT_CLEAN[3501:3669],
    part_of_paragraph_id="para_01_04",
    evidences_event_ids=["ev_ch1_nerves_exchange"],
    evidences_entity_ids=["mr_bennet", "mrs_bennet", "mrs_bennet_anxiety", "mr_bennet_amusement"],
)

pass_narrator_characterises_bennets = Passage(
    id="pass_narrator_characterises_bennets",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/textual/pass_narrator_characterises_bennets",
    novel_id="pride_and_prejudice",
    char_offset_start=3994,
    char_offset_end=4462,
    excerpt_text=CHAPTER_TEXT_CLEAN[3994:4462],
    part_of_paragraph_id="para_01_04",
    evidences_event_ids=[],
    evidences_entity_ids=["mr_bennet", "mrs_bennet", "rel_bennet_marriage"],
)

# ===========================================================================
# Temporal Anchors
# ===========================================================================

ta_exposition_phase = NarrativePosition(
    id="ta_exposition_phase",
    uri="http://narrativegraph.org/novels/pride_and_prejudice/temporal/ta_exposition_phase",
    novel_id="pride_and_prejudice",
    narrative_phase=NarrativePhase.EXPOSITION,
    phase_description=(
        "The opening expository phase of the novel.  The narrator establishes the "
        "social world, introduces the Bennet household dynamics, and plants the "
        "inciting premise: a wealthy bachelor has taken the neighbouring estate."
    ),
)

# ===========================================================================
# Novel Metadata
# ===========================================================================

metadata = NovelMetadata(
    id="pride_and_prejudice",
    uri="http://narrativegraph.org/novels/pride_and_prejudice",
    title="Pride and Prejudice",
    author="Jane Austen",
    publication_year=1813,
    source_text_hash="sha256:fixture-chapter-1-only",
    ontology_version="0.2.0",
    extraction_model="ground-truth-manual",
    processing_status=ProcessingStatus.COMPLETE,
    total_chapters=1,
    total_characters=3,
    total_events=4,
    total_relationships=1,
    total_triples=0,  # not computed for fixture
)

# ===========================================================================
# Root NovelData
# ===========================================================================

NOVEL_DATA = NovelData(
    id="pride_and_prejudice",
    uri="http://narrativegraph.org/novels/pride_and_prejudice",
    metadata=metadata,
    characters=[mr_bennet, mrs_bennet, mr_bingley],
    locations=[longbourn, netherfield_park],
    abstract_concepts=[
        marriage_as_social_contract,
        class_and_fortune,
        mr_bennet_amusement,
        mrs_bennet_anxiety,
        gentlemanly_visiting_duty,
    ],
    events=[
        ev_ch1_bennet_dialogue,
        ev_bingley_views_netherfield,
        ev_ch1_bennet_tease,
        ev_ch1_nerves_exchange,
    ],
    relationships=[rel_bennet_marriage],
    chapters=[ch_01],
    paragraphs=[para_01_01, para_01_02, para_01_03, para_01_04],
    passages=[
        pass_opening_aphorism,
        pass_however_little_known,
        pass_mrs_bennet_opens,
        pass_bingley_account,
        pass_mr_bennet_defends_lizzy,
        pass_nerves_exchange,
        pass_narrator_characterises_bennets,
    ],
    temporal_anchors=[ta_exposition_phase],
)


# ===========================================================================
# Self-validation
# ===========================================================================

if __name__ == "__main__":
    # model_validate triggers all validators including cross-collection checks.
    validated = NovelData.model_validate(NOVEL_DATA.model_dump())

    print("✓ NOVEL_DATA validated successfully.")
    print(f"  characters       : {len(validated.characters)}")
    print(f"  locations        : {len(validated.locations)}")
    print(f"  abstract_concepts: {len(validated.abstract_concepts)}")
    print(f"  events           : {len(validated.events)}")
    print(f"  relationships    : {len(validated.relationships)}")
    print(f"  chapters         : {len(validated.chapters)}")
    print(f"  paragraphs       : {len(validated.paragraphs)}")
    print(f"  passages         : {len(validated.passages)}")
    print(f"  temporal_anchors : {len(validated.temporal_anchors)}")

    # Spot-check: analepsis ordering is correct
    dialogue = next(e for e in validated.events if e.id == "ev_ch1_bennet_dialogue")
    bingley_view = next(e for e in validated.events if e.id == "ev_bingley_views_netherfield")
    assert bingley_view.story_time_order < dialogue.story_time_order, (
        "Bingley's viewing should precede the dialogue in story-time"
    )
    assert bingley_view.discourse_order > dialogue.discourse_order, (
        "Bingley's viewing should appear later in discourse order (analepsis)"
    )
    print("  ✓ Analepsis ordering: bingley_view story_time < dialogue story_time "
          "AND bingley_view discourse_order > dialogue discourse_order")

    # Spot-check: edge reference integrity (passages → entities)
    entity_ids = {c.id for c in validated.characters}
    entity_ids |= {loc.id for loc in validated.locations}
    entity_ids |= {ac.id for ac in validated.abstract_concepts}
    entity_ids |= {rel.id for rel in validated.relationships}

    for passage in validated.passages:
        for eid in passage.evidences_entity_ids:
            assert eid in entity_ids, (
                f"Passage '{passage.id}' references unknown entity '{eid}'"
            )
    print("  ✓ All passage entity references resolve.")

    print("\nAll assertions passed — fixture is valid ground truth.")
