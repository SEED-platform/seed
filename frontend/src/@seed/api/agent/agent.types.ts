export type AgentLocation = 'local' | 'remote'

export type AgentLlmStatus = {
  reachable: boolean;
  chat_model: string | null;
  embedding_model: string | null;
  semantic_search: boolean;
  location: AgentLocation;
}

// The parts of the agent an owner can switch on or off for the organization's members
export type AgentFeature = 'property_questions' | 'inventory_questions' | 'efficiency_advice'
export type AgentFeatures = Record<AgentFeature, boolean>

export type AgentStatus = {
  // Whether the agent is on for the organization, which needs it on for the server too
  enabled: boolean;
  // Which parts are on, when the agent is; missing from an older server, where all are
  features?: AgentFeatures | null;
  // Whether the SEED server has the agent on at all. Without it, there is nothing to configure, and the agent's other
  // endpoints are not found. Missing when the status could not be fetched, which says nothing about the server.
  server_enabled?: boolean;
  llm?: AgentLlmStatus | null;
  message?: string;
}

export type AgentDocumentStatus = 'indexed' | 'pending' | 'failed' | 'unsupported'

// An uploaded document of the property, or a BuildingSync or HPXML file of the view, whose ids are apart
export type AgentDocumentSource = 'document' | 'building_file'

export type AgentDocument = {
  id: number;
  source: AgentDocumentSource;
  // Uploaded documents only: 'Building energy model', 'Feasibility Report', 'Audit Report' or 'Other'
  category?: string;
  filename: string;
  file_type: string;
  created: string;
  status: AgentDocumentStatus;
  chunk_count: number;
  indexed_at: string | null;
  error: string | null;
  // Where to get the file: a media URL, fetched with the user's sign-in. Missing or null when the file is gone
  file?: string | null;
}

export type AgentDocumentsResponse = {
  documents: AgentDocument[];
}

export type AgentReindexResponse = {
  queued: number;
}

export type AgentRole = 'user' | 'assistant'

// The history the backend gets with each question: plain text only
export type AgentMessage = {
  role: AgentRole;
  content: string;
}

export type AgentSource = {
  // Matches the [n] citation markers in the answer
  n: number;
  // A document, a BuildingSync or HPXML file, or the property record, or general guidance from the reference library; or what
  // SEED holds about the property's energy use: its meter readings, and its latest BETTER analysis
  kind: 'document' | 'building_file' | 'property' | 'reference' | 'meters' | 'analysis';
  title: string;
  document_id: number | null;
  page: number | null;
  excerpt: string;
}

// A search is for words in the elements, recorded measures, and documents of the properties
export type AgentInterpretationKind = 'filter' | 'label' | 'metric' | 'percentile' | 'search'

export type AgentInterpretation = {
  kind: AgentInterpretationKind;
  text: string;
}

export type AgentSort = {
  colId: string;
  sort: 'asc' | 'desc';
}

export type AgentEvidenceKind = 'element' | 'measure' | 'document'

// Something that makes a property match, e.g., an element that is a boiler
export type AgentEvidenceItem = {
  kind: AgentEvidenceKind;
  text: string;
}

// Why a property matched, for the first few of them
export type AgentEvidence = {
  view_id: number;
  name: string;
  items: AgentEvidenceItem[];
}

export type AgentResult = {
  cycle_id: number;
  // Matching records, and all those the user can see in the cycle, or those of the list when asked about only its records
  count: number;
  total: number;
  view_ids: number[];
  truncated: boolean;
  // Whether filter_model alone reproduces view_ids; otherwise the list must also be limited to view_ids
  exact: boolean;
  // Whether only the records of the inventory list were looked at, which filter_model's filters are also those of
  in_list?: boolean;
  // An AG Grid filter model, as saved in filter groups
  filter_model: Record<string, Record<string, unknown>>;
  sort?: AgentSort[] | null;
  interpretation: AgentInterpretation[];
  // What the answer assumed, and the part of the question that it did not apply (empty when it applied all of it)
  assumptions?: string[];
  could_not_express?: string;
  // Without any, or for a question without a search, none
  evidence?: AgentEvidence[];
}

export type AgentStatusEvent = { type: 'status'; text: string }
export type AgentSourcesEvent = { type: 'sources'; sources: AgentSource[] }
export type AgentTokenEvent = { type: 'token'; text: string }
export type AgentResultEvent = { type: 'result' } & AgentResult

// What both reports say about their question: the field, and the records counted in the cycle
type AgentReportBase = {
  cycle_id: number;
  field: string;
  // The records counted, after any conditions of the question, and all those the user can see in the cycle
  count: number;
  total: number;
  interpretation: AgentInterpretation[];
  // What the report assumed, or could not do
  assumptions: string[];
  // The part of the question that it did not apply (empty when it applied all of it)
  could_not_express?: string;
}

export type AgentBreakdownRow = {
  // An instance of the access level, named with the instances above it when two share a name
  name: string;
  total: number;
  // The records with each of the table's values, and with the values it does not show
  counts: number[];
  other: number;
}

// The values of a field across, and the instances of one access level down
export type AgentBreakdownTable = {
  level: string;
  // An empty value is a record without one
  values: string[];
  rows: AgentBreakdownRow[];
  // Instances that are not shown
  more_rows: number;
  totals: { total: number; counts: number[]; other: number };
  // Records assigned above the level, so in none of its instances
  not_at_level: number;
}

export type AgentBreakdown = AgentReportBase & { kind: 'breakdown'; tables: AgentBreakdownTable[] }

// Why values count as one thing written differently: the same words, near spellings, or the model's reading of their meaning
export type AgentInconsistencyBasis = 'formatting' | 'spelling' | 'meaning'

// Where a value is used among the instances of a level, the most used first
export type AgentVariantPlaces = {
  level: string;
  places: string[];
  // Places that are not named
  more: number;
}

export type AgentVariant = {
  value: string;
  buildings: number;
  where: AgentVariantPlaces[];
}

// Values written differently for what looks like the same thing, the most used first
export type AgentInconsistencyGroup = {
  basis: AgentInconsistencyBasis[];
  buildings: number;
  variants: AgentVariant[];
}

// Every set of values written differently, not only those shown: what the server needs to list the properties to fix
export type AgentInconsistencyExport = {
  // The id of the field
  field: string;
  // The value to keep comes first in each set
  sets: { basis: AgentInconsistencyBasis[]; values: string[] }[];
  // The properties of a report that conditions narrowed, or null for all the user can see in the cycle
  view_ids: number[] | null;
}

export type AgentInconsistencies = AgentReportBase & {
  kind: 'inconsistencies';
  levels: string[];
  distinct: number;
  // Records without a value
  blank: number;
  groups: AgentInconsistencyGroup[];
  // Groups that are not shown
  more_groups: number;
  // Null when there is nothing to fix, or too much to export
  export: AgentInconsistencyExport | null;
}

export type AgentReport = AgentBreakdown | AgentInconsistencies
export type AgentReportEvent = { type: 'report' } & AgentReport

// A value of a property in one of the cycles it is in
export type AgentChartPoint = {
  cycle_id: number;
  cycle: string;
  // The first day of the cycle, which is when it is
  start: string;
  // Null when the property has no value in the cycle
  value: number | null;
}

// A value of a property over the cycles it is in, the earliest cycle first
export type AgentChart = {
  // The name of the field, and its id
  field: string;
  field_id: string;
  // The unit the values are in, which can be empty
  unit: string;
  points: AgentChartPoint[];
}
export type AgentChartEvent = { type: 'chart' } & AgentChart

// Where site EUI sits among similar buildings: the ENERGY STAR Data Explorer distribution of a property type (and, for one
// building, of its size and age), as a curve through five percentiles, with a building or the buildings drawn against it.
// Everything is in the organization's units.
export type AgentDistributionBenchmark = {
  // The property type of the data, and whether the row is of the building's own type (subcategory) or of its category
  type: string;
  level: 'subcategory' | 'category';
  // The size and age bands of the row, or All
  size: string;
  age: string;
  // How many buildings the row is of, as a range, and the year of the data
  sample: string;
  year: number | null;
  source: string;
  // Which of size and age the row could not be matched on, for lack of buildings
  relaxed: ('size' | 'age')[];
  // The buildings the row is of, as a phrase: "Office buildings of 200,000 - 499,999 ft², built 1980-1999"
  compared_with: string;
}

// One building, and the percent of similar buildings that use less than it
export type AgentDistributionMarker = {
  name: string;
  value: number;
  percentile: number;
}

// The buildings of an inventory in bins from 0, as a density so it is drawn against the curve, and how many are above the last
export type AgentDistributionHistogram = {
  edges: number[];
  density: number[];
  above: number;
}

export type AgentDistributionBuildings = {
  count: number;
  median: number;
  // The share (0 to 1) of the buildings that use more than the median of the data
  above_median: number;
}

export type AgentDistribution = {
  title: string;
  metric: string;
  unit: string;
  // The curve: the EUI and the density of buildings there, left to right
  x: number[];
  density: number[];
  // The 5th, 25th, 50th, 75th and 95th percentiles, by number
  percentiles: Record<'5' | '25' | '50' | '75' | '95', number>;
  benchmark: AgentDistributionBenchmark;
  // For one property
  marker: AgentDistributionMarker | null;
  // For the buildings of an inventory
  histogram: AgentDistributionHistogram | null;
  buildings: AgentDistributionBuildings | null;
}
export type AgentDistributionEvent = { type: 'distribution' } & AgentDistribution

// A month of a property's metered energy: kBtu of each fuel, and the month's mean outdoor temperature when it is known
export type AgentMeterMonth = {
  // YYYY-MM, and as it is shown, e.g., Jan 2023
  month: string;
  label: string;
  // The readings cover only part of the month, which the models leave out
  partial: boolean;
  temperature: number | null;
  // By fuel, without those that have no readings in the month (which is not the same as no use)
  values: Partial<Record<string, number>>;
}

// A change-point model of one fuel's average daily use (kBtu/day) against the outdoor temperature, as the CalTRACK
// billing model of OpenDSM fits it
export type AgentChangePointModel = {
  fuel: string;
  // The calendar year it was fitted to, when there is one model for each year
  year?: number;
  // 1P: constant use; 3PH and 3PC: heating or cooling below or above a change point; 5P: both
  kind: '1P' | '3PH' | '3PC' | '5P';
  // The base load: use that does not depend on the weather
  intercept: number;
  heating_slope: number | null;
  heating_change_point: number | null;
  cooling_slope: number | null;
  cooling_change_point: number | null;
  r2: number;
  cv_rmse: number;
  months: number;
  // The CalTRACK data sufficiency rules its months do not meet (it is fitted anyway, as a description)
  issues?: string[];
  // The months it was fitted to, and the fitted line through its change points
  points: { month: string; temperature: number; value: number }[];
  line: { temperature: number; value: number }[];
}

// A property's metered energy by month and fuel, with the change-point models of the fuels that have enough months
export type AgentMeterChart = {
  unit: string;
  temperature_unit: string;
  // Where the temperatures are from, or null when there are none
  weather: string | null;
  fuels: string[];
  months: AgentMeterMonth[];
  models: AgentChangePointModel[];
}
export type AgentMeterChartEvent = { type: 'meter_chart' } & AgentMeterChart

// Questions to ask next, which the agent offers after an answer
export type AgentSuggestionsEvent = { type: 'suggestions'; questions: string[] }

// What the measure advisor found about a property: its components, the measures it considered, and what is missing
export type AgentAdvisorComponent = {
  code: string;
  system: string;
  description: string;
  installation_date: string | null;
  remaining_service_life: number | null;
  condition_index: number | null;
}

export type AgentAdvisorCandidate = {
  name: string;
  category: string;
  uniformat_code: string;
  system: string;
  source: string;
}

export type AgentAdvisorEvent = {
  type: 'advisor';
  property_view_id: number;
  mode: 'summary' | 'detail';
  // Whether the components are assumed from the property's type and age, rather than recorded
  assumed_systems: boolean;
  components: AgentAdvisorComponent[];
  candidates: AgentAdvisorCandidate[];
  recorded_measures: string[];
  missing: string[];
}

export type AgentDoneEvent = { type: 'done'; seconds?: number }
export type AgentErrorEvent = { type: 'error'; message: string }

export type AgentEvent =
  | AgentStatusEvent
  | AgentSourcesEvent
  | AgentTokenEvent
  | AgentResultEvent
  | AgentReportEvent
  | AgentChartEvent
  | AgentDistributionEvent
  | AgentMeterChartEvent
  | AgentSuggestionsEvent
  | AgentAdvisorEvent
  | AgentDoneEvent
  | AgentErrorEvent

export type AgentPropertyQuestion = {
  orgId: number;
  viewId: number;
  question: string;
  history: AgentMessage[];
}

export type AgentAdviceRequest = {
  orgId: number;
  viewId: number;
  // The technical report, with an action plan, rather than the summary
  detail?: boolean;
}

// What narrows the records of the inventory list, as the list sends it to filter its rows
export type AgentListScope = {
  filters: Record<string, unknown>;
  // Only these records, and none of these
  include_view_ids?: number[];
  exclude_view_ids?: number[];
}

export type AgentInventoryQuestion = {
  orgId: number;
  cycleId: number;
  question: string;
  history: AgentMessage[];
  // Ask for questions to ask next, which takes another model call
  suggest?: boolean;
  // Look at only the records of the list, not all the user can see
  list?: AgentListScope;
}

export type AgentInventoryExamplesRequest = {
  orgId: number;
  cycleId: number;
}

export type AgentInventoryExamplesResponse = {
  // Questions the buildings of the cycle have the data for, which the chat translates
  questions: string[];
}

export type AgentInconsistencyExportRequest = {
  orgId: number;
  // The cycle of the report
  cycleId: number;
  data: AgentInconsistencyExport;
}

export type AgentDocumentsRequest = {
  orgId: number;
  viewId: number;
}

// An answer as its events arrive
export type AgentTurn = {
  text: string;
  status: string;
  sources: AgentSource[];
  result: AgentResult | null;
  // A breakdown or inconsistencies of a field, which is not a list of properties to apply to the grid
  report: AgentReport | null;
  // Values of a property over its cycles
  charts: AgentChart[];
  // Where site EUI sits among similar buildings
  distributions: AgentDistribution[];
  // A property's metered energy by month, with change-point models
  meterCharts: AgentMeterChart[];
  // Questions to ask next
  suggestions: string[];
  error: string | null;
  done: boolean;
}

// An organization's knowledge base: the reference library its agent can answer from, and what the agent uses

export type AgentKnowledgeKind = 'TKBL' | 'TRM' | 'Other'

export type AgentKnowledgeStatus = 'pending' | 'indexed' | 'failed'

export type AgentKnowledgeSource = {
  id: number;
  name: string;
  kind: AgentKnowledgeKind;
  origin: 'default' | 'upload';
  default_key: string | null;
  filename: string | null;
  created: string;
  status: AgentKnowledgeStatus;
  // Searchable passages, and an estimate of their tokens
  contexts: number;
  tokens: number;
  embedded_contexts: number;
  indexed_at: string | null;
  error: string | null;
}

// A library the agent offers to add, e.g., the ESTCP TKBL measures
export type AgentDefaultKnowledge = {
  key: string;
  name: string;
  kind: AgentKnowledgeKind;
  description: string;
  added: boolean;
}

export type AgentUsage = {
  sources?: number;
  documents?: number;
  contexts: number;
  tokens: number;
  embedded_contexts: number;
}

export type AgentConfig = {
  agent: {
    enabled: boolean;
    // Switched off by a superuser, which the owner can't undo
    admin_disabled: boolean;
    use_reference_library: boolean;
  } & AgentFeatures;
  knowledge: {
    sources: AgentKnowledgeSource[];
    totals: AgentUsage & { sources: number };
  };
  // The month's tokens against the budget a superuser set; null (or missing from an older server) for no limit
  budget?: AgentBudget | null;
  defaults: AgentDefaultKnowledge[];
  documents: AgentUsage & { documents: number };
  reading: AgentReading | null;
}

// How reading the documents of the buildings the user may see went
export type AgentReading = {
  counts: Record<AgentDocumentStatus, number>;
  // Pending documents being read now, as opposed to never read
  in_progress: number;
  // The latest failed or stuck ones
  failed: AgentFailedDocument[];
}

export type AgentFailedDocument = {
  id: number;
  source: AgentDocumentSource;
  filename: string;
  property_view_id: number | null;
  property_name: string | null;
  error: string;
  created: string;
}

// Only what was never read, failed or stuck, or everything
export type AgentReadMode = 'pending' | 'all'

export type AgentQueuedResponse = { queued: number }

export type AgentConfigUpdate = {
  orgId: number;
  enabled?: boolean;
  useReferenceLibrary?: boolean;
  features?: Partial<AgentFeatures>;
}

export type AgentDefaultKnowledgeRequest = {
  orgId: number;
  keys: string[];
}

export type AgentDefaultKnowledgeResponse = {
  queued: AgentKnowledgeSource[];
  // The keys already added
  skipped: string[];
}

export type AgentKnowledgeUploadKind = 'trm' | 'other'

export type AgentKnowledgeUpload = {
  orgId: number;
  file: File;
  kind: AgentKnowledgeUploadKind;
  name?: string;
}

export type AgentKnowledgeSourceRequest = {
  orgId: number;
  sourceId: number;
}

// Every organization's agent, for superusers

export type AgentBudget = {
  budget: number;
  spent: number;
  // spent / budget
  share: number;
  // 80% or more spent
  warning: boolean;
  // All spent: the agent refuses until next month
  exhausted: boolean;
}

export type AgentAdminOrganization = {
  id: number;
  name: string;
  parent_org_id: number | null;
  agent_enabled: boolean;
  agent_admin_disabled: boolean;
  // Set by superusers; null for no limit
  monthly_token_budget: number | null;
  spent_this_month: number;
  knowledge: AgentUsage & { sources: number };
  documents: AgentUsage & { documents: number };
  contexts: number;
  tokens: number;
}

export type AgentAdminUsage = {
  organizations: AgentAdminOrganization[];
  totals: {
    organizations: number;
    sources: number;
    documents: number;
    contexts: number;
    tokens: number;
    embedded_contexts: number;
  };
  embedding_model: string | null;
}

// What the agent has spent in tokens, for superusers

export type AgentTokenSpent = {
  requests: number;
  prompt_tokens: number;
  completion_tokens: number;
  embedding_tokens: number;
  total_tokens: number;
  // The requests whose tokens were estimated because the model server did not report them
  estimated_requests: number;
  last_used: string | null;
}

export type AgentTokenFeature = 'property_question' | 'inventory_question' | 'advice' | 'indexing'

export type AgentTokenOrganization = AgentTokenSpent & {
  id: number;
  name: string;
  parent_org_id: number | null;
  agent_enabled: boolean;
  // The distinct people who spent tokens
  users: number;
}

export type AgentTokenUser = AgentTokenSpent & {
  organization_id: number;
  organization_name: string;
  // No user: work nobody started (such as a document being read), or a user who was deleted
  user_id: number | null;
  email: string | null;
  name: string | null;
}

export type AgentTokenKind = AgentTokenSpent & {
  feature: AgentTokenFeature;
  label: string;
}

export type AgentTokenUsage = {
  period: { days: number | null; since: string | null };
  totals: AgentTokenSpent;
  organizations: AgentTokenOrganization[];
  users: AgentTokenUser[];
  features: AgentTokenKind[];
}

// The server's setup, for superusers

export type AgentAdminSetting = { name: string; value: string | number | boolean | null }

export type AgentAdminConfig = {
  settings: AgentAdminSetting[];
  llm: {
    reachable: boolean;
    chat_model?: string | null;
    embedding_model?: string | null;
    semantic_search?: boolean;
    location?: 'local' | 'remote';
    embedding_id?: string | null;
    error: string | null;
  };
  // Passages with a vector from the embedding model in use, from another model (to read again), and with none
  embeddings: { current: number; other_model: number; missing: number };
}

export type AgentConnectionStep = {
  step: 'configuration' | 'models' | 'embedding' | 'chat';
  ok: boolean;
  seconds: number;
  detail: string;
}

export type AgentAdminReadRequest = {
  mode: AgentReadMode;
  documents?: boolean;
  knowledge?: boolean;
}

export type AgentAdminReadResponse = { documents: number; knowledge: number }

// The map of questions the agent is built and tested against, for an organization's data
// Whether the agent can answer it and the organization has the data it needs, can answer it but lacks data, or it is not built
export type AgentQuestionState = 'available' | 'needs_data' | 'planned'
// Who answers: the inventory agent for the whole portfolio, the property agent for one building
export type AgentQuestionScopeName = 'inventory' | 'property'

export type AgentQuestionCounts = {
  questions: number;
} & Record<AgentQuestionState, number>

export type AgentQuestionLink = {
  id: string;
  text: string;
  // Why a person asks this next
  why: string;
}

export type AgentMapQuestion = {
  id: string;
  text: string;
  // The kind of answer it needs, e.g., filter or report for the portfolio, record or chart for a building
  intent: string;
  support: 'supported' | 'partial' | 'planned';
  interest: 'high' | 'medium' | 'low';
  state: AgentQuestionState;
  // What it needs of the data, and what the organization lacks: meters, labels, documents, `column:<name>`, and so on
  requires: string[];
  missing: string[];
  // A caveat of a partly supported question, or what a planned one lacks
  notes: string;
  leads_to: AgentQuestionLink[];
}

export type AgentQuestionTopic = {
  id: string;
  title: string;
  summary: string;
  counts: AgentQuestionCounts;
  questions: AgentMapQuestion[];
}

export type AgentQuestionScope = {
  agent: AgentQuestionScopeName;
  counts: AgentQuestionCounts;
  topics: AgentQuestionTopic[];
}

export type AgentQuestionMap = {
  // The kinds of data that questions ask for, and whether the organization has each
  data: { fact: string; has: boolean }[];
  scopes: AgentQuestionScope[];
}
