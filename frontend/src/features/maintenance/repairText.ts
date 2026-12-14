// Plain helpers for repairs (kept out of component files for fast refresh). They only read what the
// backend decided: statuses, scores and candidates come from code; the tester's answer sits beside them.
import type {
  FindingRef,
  MemberStatus,
  RepairChoice,
  RepairMember,
  RepairVersion,
  TestCodeVersion,
} from '../../api/types'

/** Groups in the order the tester works through them; new elements are listed separately. */
export const STATUS_ORDER: MemberStatus[] = ['missing', 'ambiguous', 'changed', 'unchanged']

export const STATUS_TITLE: Record<MemberStatus, string> = {
  missing: 'Missing',
  ambiguous: 'Ambiguous',
  changed: 'Changed',
  unchanged: 'Unchanged',
}

/** "{page}.{member}": how the backend names a member across pages (answers, explanations). */
export const memberKey = (member: Pick<RepairMember, 'page' | 'name'>) => `${member.page}.${member.name}`

export const sameRef = (a: FindingRef, b: FindingRef) =>
  a.inspection_id === b.inspection_id && a.finding_id === b.finding_id

export const isRef = (choice: FindingRef | string | null | undefined): choice is FindingRef =>
  typeof choice === 'object' && choice !== null

/** What the member points at once answers count (mirrors RepairMember.resolution); null = unrepaired. */
export function resolution(member: RepairMember): RepairChoice | null {
  const answer = member.answer
  if (!answer) return member.chosen ?? null
  if (isRef(answer.choice) && answer.locator) return { finding: answer.choice, locator: answer.locator }
  return null
}

/** An ambiguous member is an open question until it is answered or explicitly skipped. */
export const isOpenQuestion = (member: RepairMember) => member.status === 'ambiguous' && !member.answer

export const scoreText = (score: number) => `score ${score.toFixed(2)}`

/** The repair to show for this code: the comparison of its highest code version. */
export function currentRepair(repairs: RepairVersion[]): RepairVersion | null {
  const sorted = [...repairs].sort(
    (a, b) => b.content.code_version - a.content.code_version || b.created_at.localeCompare(a.created_at),
  )
  return sorted[0] ?? null
}

/** "tc_1 Submit with a valid email" for each case id, using the code's case titles. */
export function caseNames(code: TestCodeVersion, ids: string[]): string[] {
  return ids.map((id) => {
    const title = code.content.cases.find((c) => c.tc_id === id)?.title
    return title ? `${id} ${title}` : id
  })
}

/** One line per change approving the repair makes. */
export function plannedChanges(repair: RepairVersion): string[] {
  const lines: string[] = []
  for (const page of repair.content.pages) {
    if (page.old_url !== page.new_url) lines.push(`${page.class_name} address: ${page.old_url} → ${page.new_url}`)
  }
  let moved = 0
  for (const member of repair.content.members ?? []) {
    const target = resolution(member)
    if (!target) continue
    if (member.status === 'unchanged') {
      moved += 1
      continue
    }
    const same =
      target.locator.strategy === member.old_locator.strategy &&
      JSON.stringify(target.locator.args) === JSON.stringify(member.old_locator.args)
    lines.push(
      same
        ? `${memberKey(member)}: same locator ${target.locator.expr}, on the new page`
        : `${memberKey(member)}: ${member.old_locator.expr} → ${target.locator.expr}`,
    )
  }
  if (moved > 0) lines.push(`${moved} unchanged ${moved === 1 ? 'member points' : 'members point'} at the new pages`)
  return lines
}
