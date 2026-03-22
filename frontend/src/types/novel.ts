/**
 * Re-exports all novel / processing types from api.ts for backwards compat,
 * and adds entity domain types mirroring app/models/entities.py,
 * app/models/events.py, and app/models/relationships.py.
 */

export type {
  ProcessingStatus,
  NovelUploadResponse,
  ProcessingStatusResponse,
  NovelSummary,
} from './api'

import type {
  CharacterType,
  LocationType,
  PhysicalObjectType,
  AbstractConceptType,
  EventType,
  RelationshipType,
  SentimentValue,
  RelationshipSentiment,
  RomanticStatus,
  NarrativePhase,
} from './enums'

// ── Shared base — mirrors app/models/base.py OntologyBase / NarrativeEntityBase

export interface OntologyBase {
  id: string
  uri: string | null
}

export interface NarrativeEntityBase extends OntologyBase {
  canonical_name: string
  aliases: string[]
  description: string | null
  confidence: number
  mentioned_in: string[]
  first_appearance_chapter: number | null
}

// ── Character types — mirrors app/models/entities.py ─────────────────────────

export interface CharacterBase extends NarrativeEntityBase {
  character_type: CharacterType
  gender: string | null
  social_class: string | null
  resides_at: string | null
  participates_in_events: string[]
  is_participant_in_relationships: string[]
}

export interface Protagonist extends CharacterBase {
  character_type: 'Protagonist'
}
export interface Antagonist extends CharacterBase {
  character_type: 'Antagonist'
}
export interface SupportingCharacter extends CharacterBase {
  character_type: 'SupportingCharacter'
}

export type AnyCharacter = Protagonist | Antagonist | SupportingCharacter

// ── Location types — mirrors app/models/entities.py ──────────────────────────

export interface LocationBase extends NarrativeEntityBase {
  location_type: LocationType
  contained_in: string | null
}

export interface DwellingPlace extends LocationBase { location_type: 'DwellingPlace' }
export interface PublicVenue extends LocationBase { location_type: 'PublicVenue' }
export interface Region extends LocationBase { location_type: 'Region' }

export type AnyLocation = DwellingPlace | PublicVenue | Region

// ── PhysicalObject types ──────────────────────────────────────────────────────

export interface PhysicalObjectBase extends NarrativeEntityBase {
  physical_object_type: PhysicalObjectType
}

export interface Letter extends PhysicalObjectBase { physical_object_type: 'Letter' }
export interface Vehicle extends PhysicalObjectBase { physical_object_type: 'Vehicle' }
export interface PersonalEffect extends PhysicalObjectBase { physical_object_type: 'PersonalEffect' }

export type AnyPhysicalObject = Letter | Vehicle | PersonalEffect

// ── AbstractConcept types ─────────────────────────────────────────────────────

export interface AbstractConceptBase extends NarrativeEntityBase {
  abstract_concept_type: AbstractConceptType
}

export interface Theme extends AbstractConceptBase { abstract_concept_type: 'Theme' }
export interface Emotion extends AbstractConceptBase { abstract_concept_type: 'Emotion' }
export interface SocialNorm extends AbstractConceptBase { abstract_concept_type: 'SocialNorm' }

export type AnyAbstractConcept = Theme | Emotion | SocialNorm

// ── Event types — mirrors app/models/events.py ────────────────────────────────

export interface EventBase extends OntologyBase {
  event_type: EventType
  description: string
  excerpt_text: string | null
  participants: string[]       // character IDs
  initiator: string | null
  location: string | null
  story_time_order: number
  discourse_order: number
  chapter: number | null
  causes: string[]             // event IDs
  caused_by: string[]          // event IDs
  precedes_events: string[]    // event IDs
  occurs_within: string[]      // chapter/unit IDs
  embodies_themes: string[]    // concept IDs
  sentiment: SentimentValue | null
  importance_score: number
  narrative_phase: NarrativePhase | null
}

export interface DialogueEvent extends EventBase {
  event_type: 'DialogueEvent'
  dialogue_summary: string | null
}

export interface ActionEvent extends EventBase { event_type: 'ActionEvent' }
export interface InternalEvent extends EventBase {
  event_type: 'InternalEvent'
  focaliser: string | null
}
export interface SocialEvent extends EventBase { event_type: 'SocialEvent' }
export interface Ball extends EventBase { event_type: 'Ball' }
export interface Dinner extends EventBase { event_type: 'Dinner' }
export interface Visit extends EventBase { event_type: 'Visit' }
export interface Wedding extends EventBase { event_type: 'Wedding' }
export interface TravelEvent extends EventBase {
  event_type: 'TravelEvent'
  departure_location: string | null
  arrival_location: string | null
}
export interface ConflictEvent extends EventBase { event_type: 'ConflictEvent' }
export interface RevelationEvent extends EventBase {
  event_type: 'RevelationEvent'
  revelation_content: string | null
}

export type AnyEvent =
  | DialogueEvent | ActionEvent | InternalEvent | SocialEvent
  | Ball | Dinner | Visit | Wedding | TravelEvent | ConflictEvent | RevelationEvent

// ── Relationship types — mirrors app/models/relationships.py ──────────────────

export interface RelationshipBase extends OntologyBase {
  relationship_type: RelationshipType
  participants: [string, string]   // exactly 2 character IDs
  description: string | null
  sentiment: RelationshipSentiment | null
  start_event: string | null
  end_event: string | null
  evolves_from: string | null
  intensity: number | null         // [0.0, 1.0]
  phase_label: string | null
}

export interface FamilialRelationship extends RelationshipBase {
  relationship_type: 'FamilialRelationship'
  familial_role: string | null
}
export interface RomanticRelationship extends RelationshipBase {
  relationship_type: 'RomanticRelationship'
  romantic_status: RomanticStatus | null
}
export interface FriendshipRelationship extends RelationshipBase {
  relationship_type: 'FriendshipRelationship'
}
export interface RivalryRelationship extends RelationshipBase {
  relationship_type: 'RivalryRelationship'
}
export interface EmploymentRelationship extends RelationshipBase {
  relationship_type: 'EmploymentRelationship'
  employer: string | null
  employee: string | null
}
export interface SocialAcquaintance extends RelationshipBase {
  relationship_type: 'SocialAcquaintance'
}

export type AnyRelationship =
  | FamilialRelationship | RomanticRelationship | FriendshipRelationship
  | RivalryRelationship | EmploymentRelationship | SocialAcquaintance
