import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { mkdirSync, readFileSync } from 'node:fs'
import path from 'node:path'

// Add only reviewed cases after the feature is complete; no implicit discovery.
const cases = new Map([
  [
    'CI50',
    {
      file: 'src/features/review/reviewTouchPan.test.ts',
      name: 'CI50 touch browsing pans only in pan mode and cancels interrupted gestures',
      count: 1,
    },
  ],
  [
    'CI49',
    {
      file: 'src/features/detection/categoryVisibility.test.ts',
      name: 'CI49 category visibility retries an empty selection and rejects a late preview after image changes',
      count: 1,
    },
  ],
  [
    'CI48',
    {
      file: 'src/features/detection/redetectPanel.test.ts',
      name: 'CI48 redetection keeps the original source items and options across an uncertain acceptance',
      count: 1,
    },
  ],
  [
    'CI46',
    {
      file: 'src/features/chat/conversationLifecycle.test.ts',
      name: 'CI46 versioned recycle retry preserves the request and fences editing until explicit restore',
      count: 1,
    },
  ],
  [
    'CI47',
    {
      file: 'src/features/chat/conversationLifecycle.test.ts',
      name: 'CI47 legacy recycle retry adopts new keys and restores the readable exported record',
      count: 1,
    },
  ],
  [
    'CI45',
    {
      file: 'src/features/chat/legacyConversationRename.test.ts',
      name: 'CI45 legacy rename retry preserves its source then refreshes search and export identity',
      count: 1,
    },
  ],
  [
    'CI44',
    {
      file: 'src/features/chat/conversationBranch.test.ts',
      name: 'CI44 branch retry preserves the source revision and selected message',
      count: 1,
    },
  ],
  [
    'CI43',
    {
      file: 'src/features/chat/conversationComposer.test.ts',
      name: 'CI43 uncertain chat send keeps original request and reads the completed reply',
      count: 1,
    },
  ],
  [
    'CI42',
    {
      file: 'src/features/settings/detectionPreferences.test.ts',
      name: 'CI42 settings uncertain save retains its request then reads back a newer revision',
      count: 1,
    },
  ],
  [
    'CI41',
    {
      file: 'src/features/reports/batchReportExport.test.ts',
      name: 'CI41 batch draft consent and uncertain retry preserve every version across authority change',
      count: 1,
    },
  ],
  [
    'CI40',
    {
      file: 'src/features/chat/conversationRename.test.ts',
      name: 'CI40 uncertain title retry keeps original revision and reads back a newer result',
      count: 1,
    },
  ],
  [
    'CI39',
    {
      file: 'src/features/chat/conversationsPanel.test.ts',
      name: 'CI39 saved conversation search exports its displayed revision and releases it on patient change',
      count: 1,
    },
  ],
  [
    'CI38',
    {
      file: 'src/features/advice/adviceHistory.test.ts',
      name: 'CI38 reopened advice selection clears on paging and rejects a late old context page',
      count: 1,
    },
  ],
  [
    'CI37',
    {
      file: 'src/pages/reviewOutputs.test.ts',
      name: 'CI37 advice selection is removed when the review target changes before export',
      count: 1,
    },
  ],
  [
    'CI36',
    {
      file: 'src/features/cases/historyBatch.test.ts',
      name: 'CI36 history batch confirmation and lost response retry keep the original selection',
      count: 1,
    },
  ],
  [
    'CI35',
    {
      file: 'src/features/reports/reportRecycle.test.ts',
      name: 'CI35 lost report recycle response is read back before explicit restore',
      count: 1,
    },
  ],
  [
    'CI34',
    {
      file: 'src/features/reports/reportExport.test.ts',
      name: 'CI34 explicit raw export keeps its original request after a lost acceptance',
      count: 1,
    },
  ],
  [
    'CI33',
    {
      file: 'src/features/reports/reportsPanel.test.ts',
      name: 'CI33 report pagination rejects late downloads and releases legacy file links',
      count: 1,
    },
  ],
  [
    'CI32',
    {
      file: 'src/features/cases/casePatientEditor.test.ts',
      name: 'CI32 patient edit retry retains identity before archive and restore',
      count: 1,
    },
  ],
  [
    'CI31',
    {
      file: 'src/features/cases/caseRecycleActions.test.ts',
      name: 'CI31 a lost recycle response requires readback before explicit restoration',
      count: 1,
    },
  ],
  [
    'CI30',
    {
      file: 'src/features/cases/casesWorkspace.test.ts',
      name: 'CI30 case browsing ignores superseded details and releases snapshot images on pagination',
      count: 1,
    },
  ],
  [
    'CI29',
    {
      file: 'src/features/review/reviewWorkspace.test.ts',
      name: 'CI29 a superseded model confirmation settles the old navigation without writing',
      count: 1,
    },
  ],
  [
    'CI27',
    {
      file: 'src/features/review/reviewWorkspace.test.ts',
      name: 'CI27 review workspace submits a single confirmation without changing raw predictions',
      count: 1,
    },
  ],
  [
    'CI28',
    {
      file: 'src/features/review/reviewWorkspace.test.ts',
      name: 'CI28 review workspace retains local edits across authority changes and refuses conflicting reload',
      count: 1,
    },
  ],
  [
    'CI26',
    {
      file: 'src/features/review/reviewNoChanges.test.ts',
      name: 'CI26 first unchanged persisted draft does not post and single confirmation remains valid',
      count: 1,
    },
  ],
  [
    'CI23',
    {
      file: 'src/features/review/reviewSession.test.ts',
      name: 'CI23 session serializes operations and transfers sync safely across child scopes',
      count: 1,
    },
  ],
  [
    'CI24',
    {
      file: 'src/features/review/reviewSession.test.ts',
      name: 'CI24 router leave flushes only draft while model change requires a decision',
      count: 1,
    },
  ],
  [
    'CI25',
    {
      file: 'src/features/review/reviewSession.test.ts',
      name: 'CI25 unknown lifecycle keeps the session locked until read back transfers ownership',
      count: 1,
    },
  ],
  [
    'CI18',
    {
      file: 'src/features/review/reviewLifecycle.test.ts',
      name: 'CI18 discard flushes draft and restore starts a new editor without changing formal',
      count: 1,
    },
  ],
  [
    'CI19',
    {
      file: 'src/features/review/reviewLifecycle.test.ts',
      name: 'CI19 unknown accepted discard keeps editor until explicit read back without another post',
      count: 1,
    },
  ],
  [
    'CI20',
    {
      file: 'src/features/review/reviewLifecycle.test.ts',
      name: 'CI20 unknown accepted restore verifies persisted source before replacing editor',
      count: 1,
    },
  ],
  [
    'CI21',
    {
      file: 'src/features/review/reviewLifecycle.test.ts',
      name: 'CI21 unaccepted restore requires read back and explicit repeat with the same CAS',
      count: 1,
    },
  ],
  [
    'CI22',
    {
      file: 'src/features/review/reviewLifecycle.test.ts',
      name: 'CI22 generation change fences delayed restore and unmount cleans the old binding',
      count: 1,
    },
  ],
  [
    'AC31',
    {
      file: 'src/features/review/reviewLifecycle.contract.test.ts',
      name: 'AC31 lifecycle adapter preserves lease CAS and old content provenance',
      count: 1,
    },
  ],
  [
    'AC32',
    {
      file: 'src/features/review/reviewLifecycle.contract.test.ts',
      name: 'AC32 lifecycle restore rejects provenance from another raw result',
      count: 1,
    },
  ],
  [
    'CI17',
    {
      file: 'src/features/review/reviewSubmission.test.ts',
      name: 'CI17 review submission rejects mismatched api editor binding before any write',
      count: 1,
    },
  ],
  [
    'CI13',
    {
      file: 'src/features/review/reviewSubmission.test.ts',
      name: 'CI13 review submit waits for draft and rebinds committed baseline without clearing undo',
      count: 1,
    },
  ],
  [
    'CI14',
    {
      file: 'src/features/review/reviewSubmission.test.ts',
      name: 'CI14 unknown accepted review commit is read back without duplicate post',
      count: 1,
    },
  ],
  [
    'CI15',
    {
      file: 'src/features/review/reviewSubmission.test.ts',
      name: 'CI15 changed lease ignores late review commit and preserves local editing history',
      count: 1,
    },
  ],
  [
    'CI16',
    {
      file: 'src/features/review/reviewSubmission.test.ts',
      name: 'CI16 unknown unaccepted review commit retries exact body after checking saved draft',
      count: 1,
    },
  ],
  [
    'CI09',
    {
      file: 'src/features/review/reviewLoader.test.ts',
      name: 'CI09 review loader binds task raw draft formal image and releases owned resource',
      count: 1,
    },
  ],
  [
    'CI10',
    {
      file: 'src/features/review/reviewLoader.test.ts',
      name: 'CI10 review loader rejects another patient before reading raw or pixels',
      count: 1,
    },
  ],
  [
    'CI11',
    {
      file: 'src/features/review/reviewLoader.test.ts',
      name: 'CI11 review loader ignores old asset after selection changes and revokes on generation change',
      count: 1,
    },
  ],
  [
    'CI12',
    {
      file: 'src/features/review/reviewLoader.test.ts',
      name: 'CI12 review loader rejects decoded dimensions and revokes invalid image',
      count: 1,
    },
  ],
  [
    'UL31',
    {
      file: 'src/features/review/draftSynchronizer.test.ts',
      name: 'UL31 completed edits debounce max wait and late acknowledgement preserve newer commands',
      count: 1,
    },
  ],
  [
    'UL32',
    {
      file: 'src/features/review/draftSynchronizer.test.ts',
      name: 'UL32 uncertain write reconciles exact snapshot before later edit and stops on remote conflict',
      count: 1,
    },
  ],
  [
    'UL33',
    {
      file: 'src/features/review/draftSynchronizer.test.ts',
      name: 'UL33 changed permission invalidates pending response and retains unsynchronized editor',
      count: 1,
    },
  ],
  [
    'UL28',
    {
      file: 'src/features/review/reviewCore.test.ts',
      name: 'UL28 review viewport keeps pointer anchor and gesture coordinates in image space',
      count: 1,
    },
  ],
  [
    'UL29',
    {
      file: 'src/features/review/reviewCore.test.ts',
      name: 'UL29 review edit restore undo chain keeps original predictions and explicit confirmation',
      count: 1,
    },
  ],
  [
    'UL30',
    {
      file: 'src/features/review/reviewCore.test.ts',
      name: 'UL30 late draft acknowledgement keeps newer edits and bounded undo baseline',
      count: 1,
    },
  ],
  [
    'CI05',
    {
      file: 'src/features/detection/imageInteractions.test.ts',
      name: 'CI05 hover lens samples edge pixels adjusts zoom and clears pending work',
      count: 1,
    },
  ],
  [
    'CI06',
    {
      file: 'src/features/detection/imageInteractions.test.ts',
      name: 'CI06 dual model slider preserves model order clip position and resource cleanup',
      count: 1,
    },
  ],
  [
    'CI07',
    {
      file: 'src/features/detection/imageInteractions.test.ts',
      name: 'CI07 single model slider compares normalized original with its annotation',
      count: 1,
    },
  ],
  [
    'CI08',
    {
      file: 'src/features/detection/imageInteractions.test.ts',
      name: 'CI08 touch motion does not start the hover lens',
      count: 1,
    },
  ],
  [
    'CI03',
    {
      file: 'src/features/detection/workbench.test.ts',
      name: 'CI03 workbench create upload detect save and reopen uses business client',
      count: 1,
    },
  ],
  [
    'CI04',
    {
      file: 'src/features/detection/workbench.test.ts',
      name: 'CI04 draft preservation and uncertain save retry keep original identity',
      count: 1,
    },
  ],
  [
    'CI01',
    {
      file: 'src/app/application.session.test.ts',
      name: 'CI01 login error retry read-only acquire release and logout',
      count: 1,
    },
  ],
  [
    'CI02',
    {
      file: 'src/app/application.session.test.ts',
      name: 'CI02 takeover requires dialog confirmation and restores focus',
      count: 1,
    },
  ],
  [
    'AC30',
    {
      file: 'src/features/session/session.contract.test.ts',
      name: 'AC30 frontend handshake blocks editing until build is repaired',
      count: 1,
    },
  ],
  [
    'UL26',
    {
      file: 'src/features/session/sessionLifecycle.test.ts',
      name: 'UL26 heartbeat visibility recovery and lifecycle cleanup',
      count: 1,
    },
  ],
  [
    'AC22',
    {
      file: 'src/features/session/session.contract.test.ts',
      name: 'AC22 session lifecycle and business headers',
      count: 1,
    },
  ],
  [
    'AC23',
    {
      file: 'src/features/session/session.contract.test.ts',
      name: 'AC23 expired session fences a late successful response',
      count: 1,
    },
  ],
  [
    'AC24',
    {
      file: 'src/features/session/session.contract.test.ts',
      name: 'AC24 lease conflict stops writes until explicit takeover',
      count: 1,
    },
  ],
  [
    'AC25',
    {
      file: 'src/features/session/session.contract.test.ts',
      name: 'AC25 uncertain write timeout preserves explicit retry identity',
      count: 1,
    },
  ],
  [
    'AC26',
    {
      file: 'src/features/session/session.contract.test.ts',
      name: 'AC26 switching context cancels only UI waiting',
      count: 1,
    },
  ],
])
const ids = process.argv.slice(2)
if (!ids.length || new Set(ids).size !== ids.length || ids.some((id) => !cases.has(id))) {
  console.error(
    `Specify reviewed case IDs. Current selection: ${[...cases.keys()].join(', ') || '(none)'}`,
  )
  process.exit(2)
}
for (const id of ids) {
  const selected = cases.get(id)
  const directory = fileURLToPath(new URL('../../artifacts/P2-01/test-runs/', import.meta.url))
  mkdirSync(directory, { recursive: true })
  const output = path.join(directory, `${id}-${Date.now()}.json`)
  const result = spawnSync(
    process.execPath,
    [
      fileURLToPath(new URL('../node_modules/vitest/vitest.mjs', import.meta.url)),
      'run',
      selected.file,
      '-t',
      `^${selected.name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}$`,
      '--reporter=json',
      `--outputFile=${output}`,
    ],
    { stdio: 'inherit' },
  )
  if (result.status !== 0) process.exit(result.status ?? 1)
  const report = JSON.parse(readFileSync(output, 'utf8'))
  const executed = report.testResults
    .flatMap((suite) => suite.assertionResults)
    .filter(
      (test) => test.status !== 'pending' && test.status !== 'skipped' && test.status !== 'todo',
    )
  if (executed.length !== selected.count || executed.some((test) => test.status !== 'passed')) {
    console.error(`${id}: expected ${selected.count} passing cases, collected ${executed.length}`)
    process.exit(1)
  }
}
