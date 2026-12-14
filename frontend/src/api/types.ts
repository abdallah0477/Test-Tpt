// The ONE place where the app names API types (AD-14).
// Everything here is an alias into the generated `schema.d.ts`; nothing is hand-written.
// If a name stops compiling after `npm run gen:types`, fix the alias here, not in the features.
import type { components, paths } from './schema'

type Schemas = components['schemas']

// ---- contract models (names come from contracts/models.py and events.py)
export type Session = Schemas['Session']
export type Inspection = Schemas['Inspection']
export type InspectionStatus = Schemas['InspectionStatus']
export type InspectionCounts = Schemas['InspectionCounts']
export type Finding = Schemas['Finding']
export type BBox = Schemas['BBox']
export type Visibility = Schemas['Visibility']
export type LocatorCandidate = Schemas['LocatorCandidate']
export type Reliability = Schemas['Reliability']
export type Health = Schemas['Health']
export type ModelStatus = Schemas['ModelStatus']
export type ErrorBody = Schemas['ErrorBody']
export type ErrorEnvelope = Schemas['ErrorEnvelope']

// ---- SSE events (discriminated on `event`)
export type SseEvent = Schemas['SseEvent']
export type DoneData = Schemas['DoneData']
export type FailedData = Schemas['FailedData']

// ---- route-specific shapes, taken from the operations so they follow the backend's naming
type Success = 200 | 201 | 202
type JsonOk<Op> = Op extends { responses: infer R }
  ? {
      [K in keyof R & Success]: R[K] extends { content: { 'application/json': infer T } } ? T : never
    }[keyof R & Success]
  : never
type JsonBody<Op> = Op extends { requestBody?: { content: { 'application/json': infer T } } } ? T : never

/** One row of GET /session/{session_id}/inspections. */
export type InspectionSummary = JsonOk<paths['/api/v1/session/{session_id}/inspections']['get']>[number]

/** Body of POST /inspection. */
export type StartInspectionRequest = JsonBody<paths['/api/v1/inspection']['post']>

/** Response of POST /inspection, /inspection/{id}/retry and /inspection/reinspect. */
export type StartedJob = JsonOk<paths['/api/v1/inspection']['post']>

// ---- Epic 2: goal, Scope, filters
export type GoalEntry = Schemas['GoalEntry']
export type FindingRef = Schemas['FindingRef']
export type Scope = Schemas['Scope']

export type ScopeFilters = Schemas['ScopeFilters']
export type BlockedOrigins = Schemas['BlockedOrigins']
export type GoalRequest = Schemas['GoalRequest']
export type ScopeRequest = Schemas['ScopeRequest']
export type FilterPreviewRequest = Schemas['FilterPreviewRequest']
export type FilterPreview = Schemas['FilterPreview']

// ---- Epic 3: assistant, clarification, usage
export type AssistantJob = Schemas['AssistantJob']
export type AssistantResponse = Schemas['AssistantResponse']
export type ResponseSections = Schemas['ResponseSections']
export type ResponseItem = Schemas['ResponseItem']
export type ClarificationTurn = Schemas['ClarificationTurn']
export type ConfidenceReport = Schemas['ConfidenceReport']
export type ModelCallRecord = Schemas['ModelCallRecord']
export type ResponseUsage = Schemas['ResponseUsage']
export type SessionUsage = Schemas['SessionUsage']

// ---- Epic 5: test design (plan generation, editing, clarification, approval)
export type Basis = Schemas['Basis']
export type TestStep = Schemas['TestStep']
export type Precondition = Schemas['Precondition']
export type ExpectedResult = Schemas['ExpectedResult']
export type TestCase = Schemas['TestCase']
export type TestPlanContent = Schemas['TestPlanContent']
export type TestPlanVersion = Schemas['TestPlanVersion']
export type TestPlanEditResult = Schemas['TestPlanEditResult']
export type TestPlanSummary = Schemas['TestPlanSummary']
export type PlanJob = Schemas['PlanJob']
export type PlanClarificationTurn = Schemas['PlanClarificationTurn']
export type ApprovePlanRequest = Schemas['ApprovePlanRequest']
export type EditPrecondition = Schemas['EditPrecondition']
export type EditExpected = Schemas['EditExpected']
export type EditTestCase = Schemas['EditTestCase']
export type EditPlanRequest = Schemas['EditPlanRequest']
export type Approval = Schemas['Approval']

// ---- Epic 6: code generation, validation, live verification, locator swap, G2
export type TestCodeVersion = Schemas['TestCodeVersion']
export type CodeFile = Schemas['CodeFile']
export type Member = Schemas['Member']
export type CodeValidation = Schemas['CodeValidation']
export type ValidationRecord = Schemas['ValidationRecord']
export type ValidationProblem = Schemas['ValidationProblem']
export type SwapLocatorRequest = Schemas['SwapLocatorRequest']
export type ApproveCodeRequest = Schemas['ApproveCodeRequest']
export type VerifyJob = Schemas['VerifyJob']

// ---- Epic 7: running approved code (G3, G4), results, feedback, revision
export type ApproveRunRequest = Schemas['ApproveRunRequest']
export type StartRunRequest = Schemas['StartRunRequest']
export type RunStarted = Schemas['RunStarted']
export type VersionApprovals = Schemas['VersionApprovals']
export type Run = Schemas['Run']
export type RunResult = Schemas['RunResult']
export type RunCase = Schemas['RunCase']
export type RunFeedback = Schemas['RunFeedback']
export type PlanProposal = Schemas['PlanProposal']
export type CaseChange = Schemas['CaseChange']

// ---- Epic 8: maintenance (rescan and compare, explanations, answers, G5 approve and apply)
export type PageObject = Schemas['PageObject']
export type CodeWarning = Schemas['CodeWarning']
export type MemberStatus = Schemas['MemberStatus']
export type RepairVersion = Schemas['RepairVersion']
export type RepairContent = Schemas['RepairContent']
export type RepairMember = Schemas['RepairMember']
export type RepairCandidate = Schemas['RepairCandidate']
export type RepairChoice = Schemas['RepairChoice']
export type RepairAnswer = Schemas['RepairAnswer']
export type RepairLocator = Schemas['RepairLocator']
export type RepairPage = Schemas['RepairPage']
export type RepairFlag = Schemas['RepairFlag']
export type RepairApplied = Schemas['RepairApplied']
export type RepairExplanation = Schemas['RepairExplanation']
export type FieldDifference = Schemas['FieldDifference']
export type CaseToEdit = Schemas['CaseToEdit']
export type UnrepairedMember = Schemas['UnrepairedMember']
export type ExplainJob = Schemas['ExplainJob']
export type RescanRequest = JsonBody<paths['/api/v1/maintenance/rescans']['post']>
export type RepairAnswerRequest = JsonBody<paths['/api/v1/maintenance/repairs/{rep_id}/answers']['post']>
export type ApproveRepairRequest = JsonBody<paths['/api/v1/maintenance/repairs/{rep_id}/approve']['post']>

// ---- Epic 9: version history (list, diff, restore) and average model response time
export type VersionKind = Schemas['VersionList']['kind']
export type VersionList = Schemas['VersionList']
export type VersionInfo = Schemas['VersionInfo']
export type VersionApproval = Schemas['VersionApproval']
export type VersionDiff = Schemas['VersionDiff']
export type FileDiff = Schemas['FileDiff']
export type DiffLine = Schemas['DiffLine']
export type RestoreRequest = Schemas['RestoreRequest']
export type RestoreResult = Schemas['RestoreResult']
export type Averages = Schemas['Averages']
export type Avg = Schemas['Avg']
