/**
 * TypeScript enum types — exact mirrors of Python StrEnum values in
 * app/models/enums.py.  All values are the literal strings used by the API.
 */

// ── NarrativeEntity subclass discriminators ───────────────────────────────────

export type CharacterType =
  | 'Protagonist'
  | 'Antagonist'
  | 'SupportingCharacter'

export type LocationType =
  | 'DwellingPlace'
  | 'PublicVenue'
  | 'Region'

export type PhysicalObjectType =
  | 'Letter'
  | 'Vehicle'
  | 'PersonalEffect'

export type AbstractConceptType =
  | 'Theme'
  | 'Emotion'
  | 'SocialNorm'

// ── Event type discriminator ──────────────────────────────────────────────────

export type EventType =
  | 'DialogueEvent'
  | 'ActionEvent'
  | 'InternalEvent'
  | 'SocialEvent'
  | 'Ball'
  | 'Dinner'
  | 'Visit'
  | 'Wedding'
  | 'TravelEvent'
  | 'ConflictEvent'
  | 'RevelationEvent'

// ── Relationship type discriminator ──────────────────────────────────────────

export type RelationshipType =
  | 'FamilialRelationship'
  | 'RomanticRelationship'
  | 'FriendshipRelationship'
  | 'RivalryRelationship'
  | 'EmploymentRelationship'
  | 'SocialAcquaintance'

// ── Constrained datatype values ───────────────────────────────────────────────

export type SentimentValue = 'positive' | 'negative' | 'neutral' | 'mixed'

export type RelationshipSentiment =
  | 'positive'
  | 'negative'
  | 'neutral'
  | 'mixed'
  | 'ambivalent'

export type RomanticStatus =
  | 'interested'
  | 'courting'
  | 'engaged'
  | 'married'
  | 'separated'
  | 'widowed'

export type NarrativePhase =
  | 'exposition'
  | 'rising_action'
  | 'climax'
  | 'falling_action'
  | 'resolution'

// ── Visualisation grouping ────────────────────────────────────────────────────

/** Root-class group for colour assignment in the visualiser. */
export type OntologyNodeGroup =
  | 'Character'
  | 'Location'
  | 'PhysicalObject'
  | 'AbstractConcept'
  | 'Event'
  | 'Relationship'

/** All 29 OWL ObjectProperty local names used as GraphEdge.type. */
export type ObjectPropertyName =
  // Event participation
  | 'hasEventParticipant'
  | 'participatesIn'
  | 'initiates'
  // Spatial
  | 'occursAt'
  | 'departureLocation'
  | 'arrivalLocation'
  | 'containedIn'
  | 'residesAt'
  // Temporal
  | 'precedes'
  | 'follows'
  | 'narratedBefore'
  // Causal
  | 'causes'
  // Event structure
  | 'subEventOf'
  | 'hasTemporalAnchor'
  // Relationship
  | 'hasParticipant'
  | 'isParticipantIn'
  | 'startEvent'
  | 'endEvent'
  | 'evolvesFrom'
  // Semantic / thematic
  | 'embodies'
  | 'hasEmotionalValence'
  | 'experiencesEmotion'
  | 'perceives'
  | 'governedBy'
  // Provenance
  | 'mentionedIn'
  | 'occursWithin'
  | 'containsUnit'
  | 'partOfUnit'
  | 'usesVehicle'

// ── Human-readable label map ──────────────────────────────────────────────────

export const OBJECT_PROPERTY_LABELS: Record<ObjectPropertyName, string> = {
  hasEventParticipant: 'has event participant',
  participatesIn: 'participates in',
  initiates: 'initiates',
  occursAt: 'occurs at',
  departureLocation: 'departure location',
  arrivalLocation: 'arrival location',
  containedIn: 'contained in',
  residesAt: 'resides at',
  precedes: 'precedes',
  follows: 'follows',
  narratedBefore: 'narrated before',
  causes: 'causes',
  subEventOf: 'sub event of',
  hasTemporalAnchor: 'has temporal anchor',
  hasParticipant: 'has participant',
  isParticipantIn: 'is participant in',
  startEvent: 'start event',
  endEvent: 'end event',
  evolvesFrom: 'evolves from',
  embodies: 'embodies',
  hasEmotionalValence: 'has emotional valence',
  experiencesEmotion: 'experiences emotion',
  perceives: 'perceives',
  governedBy: 'governed by',
  mentionedIn: 'mentioned in',
  occursWithin: 'occurs within',
  containsUnit: 'contains unit',
  partOfUnit: 'part of unit',
  usesVehicle: 'uses vehicle',
}

// ── Node group colour palette ─────────────────────────────────────────────────

// Warm palette — luminous against the deep dark canvas background
export const NODE_GROUP_COLORS: Record<OntologyNodeGroup, string> = {
  Character:       '#a090d8',  // warm lavender
  Location:        '#68b898',  // sage teal
  PhysicalObject:  '#d4a848',  // gold
  AbstractConcept: '#b888d0',  // violet
  Event:           '#d08878',  // warm rose
  Relationship:    '#d08858',  // amber-orange
}

export const ALL_NODE_GROUPS: OntologyNodeGroup[] = [
  'Character',
  'Location',
  'PhysicalObject',
  'AbstractConcept',
  'Event',
  'Relationship',
]

export const ALL_EVENT_TYPES: EventType[] = [
  'DialogueEvent', 'ActionEvent', 'InternalEvent', 'SocialEvent',
  'Ball', 'Dinner', 'Visit', 'Wedding', 'TravelEvent', 'ConflictEvent', 'RevelationEvent',
]

export const ALL_RELATIONSHIP_TYPES: RelationshipType[] = [
  'FamilialRelationship', 'RomanticRelationship', 'FriendshipRelationship',
  'RivalryRelationship', 'EmploymentRelationship', 'SocialAcquaintance',
]
