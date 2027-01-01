'use strict'
// Check the types again and again in one process: only what a change affects is looked at.
// Each line of the input has the files that differ from the disk; each line of the output has
// the errors.
const path = require('path')
const readline = require('readline')

const [, , library, config] = process.argv
const ts = require(library)
if (!ts.createSemanticDiagnosticsBuilderProgram) process.exit(3)

let overlay = new Map()
const cache = new Map()

function read(name) {
  const key = path.resolve(name)
  return overlay.has(key) ? overlay.get(key) : ts.sys.readFile(name)
}

function parse(file) {
  const host = { ...ts.sys, onUnRecoverableConfigFileDiagnostic() {} }
  return ts.getParsedCommandLineOfConfigFile(file, { noEmit: true, incremental: false }, host)
}

function projects(file, seen = new Set()) {
  if (seen.has(file)) return []
  seen.add(file)
  const parsed = parse(file)
  if (!parsed) return []
  if (parsed.fileNames.length || !parsed.projectReferences) return [project(parsed)]
  return parsed.projectReferences.flatMap((each) =>
    projects(path.resolve(ts.resolveProjectReferencePath(each)), seen))
}

function project(parsed) {
  const options = { ...parsed.options, noEmit: true }
  for (const name of ['composite', 'incremental', 'tsBuildInfoFile', 'emitDeclarationOnly']) {
    delete options[name]
  }
  const host = ts.createCompilerHost(options, true)
  host.readFile = read
  host.fileExists = (name) => overlay.has(path.resolve(name)) || ts.sys.fileExists(name)
  host.useSourceOfProjectReferenceRedirect = () => true
  host.getSourceFile = (name, target) => {
    const text = read(name)
    if (text === undefined) return undefined
    const key = `${name}\0${JSON.stringify(target)}`
    const old = cache.get(key)
    if (old && old.text === text) return old
    const file = ts.createSourceFile(name, text, target, true)
    file.version = String(Math.random())
    cache.set(key, file)
    return file
  }
  let builder
  return () => {
    builder = ts.createSemanticDiagnosticsBuilderProgram(
      parsed.fileNames, options, host, builder, undefined, parsed.projectReferences)
    return [
      ...builder.getGlobalDiagnostics(),
      ...builder.getSyntacticDiagnostics(),
      ...builder.getSemanticDiagnostics(),
    ]
  }
}

const all = projects(path.resolve(config))
readline.createInterface({ input: process.stdin }).on('line', (line) => {
  overlay = new Map(Object.entries(JSON.parse(line)).map(([name, text]) => [path.resolve(name), text]))
  const errors = all.flatMap((check) => check()).filter((each) => each.category === 1).map((each) =>
    `${each.file ? path.relative(process.cwd(), each.file.fileName) : ''} TS${each.code} ` +
    ts.flattenDiagnosticMessageText(each.messageText, ' '))
  process.stdout.write(JSON.stringify(errors) + '\n')
})
