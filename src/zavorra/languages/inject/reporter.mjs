// One line of JSON for each test that node ran, with the file that it ran for.
//
// A test says where it was made, which can be a helper that many files use. The summary of each
// file comes after its tests, in the versions of node that have it.
export default async function* (source) {
  const above = []
  let waiting = []
  const write = (tests, file) => tests.map(t => JSON.stringify({ ...t, file: file ?? t.file }) + '\n').join('')
  for await (const { type, data } of source) {
    if (type === 'test:summary' && data.file) {
      yield write(waiting, data.file)
      waiting = []
    }
    if (type !== 'test:start' && type !== 'test:pass' && type !== 'test:fail') continue
    above.length = data.nesting
    above[data.nesting] = data.name
    if (type === 'test:start' || data.details?.type === 'suite') continue
    const skipped = data.skip !== undefined || data.todo !== undefined
    waiting.push({
      file: data.file ?? '',
      name: above.join(' > '),
      status: skipped ? 'skipped' : type === 'test:pass' ? 'passed' : 'failed',
      seconds: (data.details?.duration_ms ?? 0) / 1000,
    })
  }
  yield write(waiting)
}
