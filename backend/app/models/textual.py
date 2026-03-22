"""
TextualUnit Pydantic models.

Maps the ``narr:TextualUnit`` class hierarchy to Pydantic v2 models.
TextualUnit instances provide the provenance chain from graph nodes back to
the source text.  The hierarchy:

  TextualUnitBase  (abstract)
    ├─ Chapter    — coarsest division; primary Timeline axis
    ├─ Paragraph  — intermediate; identified by index within chapter
    └─ Passage    — finest-grained; carries character offsets and excerpt text

Containment: Chapter →(containsUnit)→ Paragraph →(containsUnit)→ Passage
Inverse:     Passage →(partOfUnit)→ Paragraph →(partOfUnit)→ Chapter
"""

from __future__ import annotations

from pydantic import ConfigDict, Field, model_validator

from app.models.base import OntologyBase


class TextualUnitBase(OntologyBase):
    """
    Abstract base for all ``narr:TextualUnit`` subclasses.

    TextualUnits are not NarrativeEntities — they belong to the discourse
    layer, not the story-world layer.
    """

    novel_id: str = Field(
        ...,
        description=(
            "ID of the novel this textual unit belongs to. Required to scope "
            "provenance links correctly in a multi-novel graph store. "
            "Example: 'pride_and_prejudice'."
        ),
    )


class Chapter(TextualUnitBase):
    """
    ``narr:Chapter`` — the coarsest standard division of a novel's text.

    Primary axis for the Timeline visualisation.  Chapter IDs are slugs of
    the form ``ch_<number>``, e.g. ``ch_01``, ``ch_18``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "ch_18",
                "uri": "http://narrativegraph.org/novels/pride_and_prejudice/chapters/ch_18",
                "novel_id": "pride_and_prejudice",
                "chapter_number": 18,
                "chapter_title": None,
                "text": "Till Elizabeth entered the drawing-room at Netherfield...",
                "start_line": 4801,
                "end_line": 5102,
                "contains_paragraph_ids": ["para_18_0", "para_18_1"],
                "event_ids": ["ev_netherfield_ball"],
            }
        }
    )

    # narr:chapterNumber (owl:FunctionalProperty)
    chapter_number: int = Field(
        ...,
        ge=1,
        description=(
            "1-based ordinal number of this chapter in the novel. Maps to "
            "narr:chapterNumber (owl:FunctionalProperty). Used to sort chapters "
            "and as the primary timeline bucket. Example: 18."
        ),
    )

    # narr:chapterTitle (optional)
    chapter_title: str | None = Field(
        default=None,
        description=(
            "Title of this chapter, if the novel uses titled chapters. Maps to "
            "narr:chapterTitle. Example: 'Chapter XVIII' or 'The Ball'."
        ),
    )

    # Full text content of the chapter (stored for chunking / re-extraction)
    text: str | None = Field(
        default=None,
        description=(
            "Full plain-text content of this chapter. Not an OWL property; "
            "stored as a large string for re-chunking and passage lookup. "
            "May be omitted in API responses to reduce payload size; "
            "available via the /api/v1/novels/{id}/chapters/{num}/text endpoint."
        ),
    )

    # Line-based offsets within the source text file
    start_line: int | None = Field(
        default=None,
        ge=0,
        description=(
            "0-based line number in the source text file where this chapter "
            "begins. Used for chunker bookkeeping and line-range highlighting. "
            "Example: 4801."
        ),
    )

    end_line: int | None = Field(
        default=None,
        ge=0,
        description=(
            "0-based line number in the source text file where this chapter "
            "ends (exclusive). Example: 5102."
        ),
    )

    # narr:containsUnit (→ Paragraph IDs)
    contains_paragraph_ids: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Paragraph instances contained within this chapter. Maps to "
            "narr:containsUnit. Populated by the chunker. "
            "Example: ['para_18_0', 'para_18_1']."
        ),
    )

    # Convenience: IDs of events that occur within this chapter
    event_ids: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances whose narr:occursWithin points to this "
            "chapter. Populated by the graph builder as an inverse. "
            "Example: ['ev_netherfield_ball', 'ev_darcy_elizabeth_dance']."
        ),
    )

    @model_validator(mode="after")
    def end_line_after_start(self) -> "Chapter":
        if self.start_line is not None and self.end_line is not None:
            if self.end_line <= self.start_line:
                raise ValueError(
                    f"end_line ({self.end_line}) must be greater than "
                    f"start_line ({self.start_line})."
                )
        return self


class Paragraph(TextualUnitBase):
    """
    ``narr:Paragraph`` — a typographic paragraph within a Chapter.

    IDs follow the pattern ``para_<chapter_number>_<index>``,
    e.g. ``para_18_3``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "para_18_3",
                "novel_id": "pride_and_prejudice",
                "paragraph_index": 3,
                "part_of_chapter_id": "ch_18",
                "text": (
                    "Elizabeth took her place in the set, and could not help remarking, "
                    "as they began the dance, the full superiority of Mr. Darcy's "
                    "figure; but she was surprised that he should ask her."
                ),
                "contains_passage_ids": ["passage_0203"],
            }
        }
    )

    # narr:paragraphIndex (owl:FunctionalProperty)
    paragraph_index: int = Field(
        ...,
        ge=0,
        description=(
            "0-based index of this paragraph within its parent chapter. Maps to "
            "narr:paragraphIndex (owl:FunctionalProperty). Used for reconstructing "
            "document order without requiring the full text. Example: 3."
        ),
    )

    # narr:partOfUnit (→ Chapter ID)
    part_of_chapter_id: str = Field(
        ...,
        description=(
            "ID of the Chapter that contains this paragraph. Maps to "
            "narr:partOfUnit (inverse of narr:containsUnit). "
            "Example: 'ch_18'."
        ),
    )

    # Full text of this paragraph
    text: str | None = Field(
        default=None,
        description=(
            "Full plain-text content of this paragraph. Not stored in the RDF "
            "graph (too granular); held in the application layer for Passage "
            "extraction. Example: 'Elizabeth took her place in the set…'."
        ),
    )

    # narr:containsUnit (→ Passage IDs)
    contains_passage_ids: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Passage instances extracted from this paragraph. Maps to "
            "narr:containsUnit. Example: ['passage_0203', 'passage_0204']."
        ),
    )


class Passage(TextualUnitBase):
    """
    ``narr:Passage`` — a short, quotable excerpt that directly evidences an
    entity, event, or relationship.

    Carries character-level offsets for exact source text highlighting.
    IDs follow the pattern ``passage_<zero_padded_index>``,
    e.g. ``passage_0042``.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "passage_0042",
                "novel_id": "pride_and_prejudice",
                "char_offset_start": 14823,
                "char_offset_end": 14991,
                "excerpt_text": (
                    "'In vain have I struggled. It will not do. My feelings will "
                    "not be repressed. You must allow me to tell you how ardently "
                    "I admire and love you.'"
                ),
                "part_of_paragraph_id": "para_34_2",
                "evidences_event_ids": ["ev_darcy_proposal_1"],
                "evidences_entity_ids": ["fitzwilliam_darcy", "elizabeth_bennet"],
            }
        }
    )

    # narr:charOffsetStart (owl:FunctionalProperty)
    char_offset_start: int = Field(
        ...,
        ge=0,
        description=(
            "0-based character offset in the source text string where this "
            "passage begins. Maps to narr:charOffsetStart. Used by the frontend "
            "to highlight source text when a graph node is selected. Example: 14823."
        ),
    )

    # narr:charOffsetEnd (owl:FunctionalProperty)
    char_offset_end: int = Field(
        ...,
        ge=0,
        description=(
            "0-based character offset in the source text string where this "
            "passage ends (exclusive). The passage text is "
            "source[char_offset_start:char_offset_end]. Maps to narr:charOffsetEnd. "
            "Example: 14991."
        ),
    )

    # narr:excerptText (the literal text of this passage)
    excerpt_text: str = Field(
        ...,
        min_length=1,
        description=(
            "The verbatim text of this passage, exactly as it appears in the "
            "source (including punctuation and quotation marks). Maps to "
            "narr:excerptText on the Passage instance. "
            "Example: '\"In vain have I struggled…\"'."
        ),
    )

    # narr:partOfUnit (→ Paragraph ID)
    part_of_paragraph_id: str = Field(
        ...,
        description=(
            "ID of the Paragraph that contains this passage. Maps to "
            "narr:partOfUnit. Example: 'para_34_2'."
        ),
    )

    # Convenience reverse-links (populated by graph builder)
    evidences_event_ids: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of Event instances whose narr:occursWithin points to this "
            "passage. Populated by the graph builder as a convenience inverse. "
            "Example: ['ev_darcy_proposal_1']."
        ),
    )

    evidences_entity_ids: list[str] = Field(
        default_factory=list,
        description=(
            "IDs of NarrativeEntity instances whose narr:mentionedIn points to "
            "this passage. Populated by the graph builder. "
            "Example: ['fitzwilliam_darcy', 'elizabeth_bennet']."
        ),
    )

    @model_validator(mode="after")
    def end_after_start(self) -> "Passage":
        if self.char_offset_end <= self.char_offset_start:
            raise ValueError(
                f"char_offset_end ({self.char_offset_end}) must be greater than "
                f"char_offset_start ({self.char_offset_start})."
            )
        return self

    @property
    def length(self) -> int:
        """Number of characters in this passage."""
        return self.char_offset_end - self.char_offset_start
