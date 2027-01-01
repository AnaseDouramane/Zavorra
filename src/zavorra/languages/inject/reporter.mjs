// One line of JSON for each test that node ran, with the file that it is in.
const names = new Map()

export default async function* (source) {
  for await (const { type, data } of source) {
    if (type !== 'test:start' && type !== 'test:pass' && type !== 'test:fail') continue
    const file = data.file ?? ''
    if (!names.has(file)) names.set(file, [])
    const above = names.get(file)
    above.length = data.nesting
    above[data.nesting] = data.name
    if (type === 'test:start' || data.details?.type === 'suite') continue
    const skipped = data.skip !== undefined || data.todo !== undefined
    yield JSON.stringify({
      file,
      name: above.join(' > '),
      status: skipped ? 'skipped' : type === 'test:pass' ? 'passed' : 'failed',
      seconds: (data.details?.duration_ms ?? 0) / 1000,
    }) + '\n'
  }
}
