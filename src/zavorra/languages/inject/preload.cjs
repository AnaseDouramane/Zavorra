'use strict'
// Write down which lines run, and in which test file. `NODE_OPTIONS` loads this in every process.
const fs = require('fs')
const path = require('path')

const folder = process.env.ZAVORRA_HITS
if (folder && !process.__zv) {
  const { threadId } = require('worker_threads')
  const write = fs.writeSync
  const isTest = process.env.NODE_TEST_CONTEXT && process.argv[1]
  if (isTest) process.env.ZAVORRA_UNIT = path.resolve(process.argv[1])
  const mine = process.env.ZAVORRA_UNIT || ''
  const seen = new Map()
  let file
  process.__zv = function (number, unit) {
    if (unit === undefined) unit = process.__zvfile || mine
    let numbers = seen.get(unit)
    if (!numbers) seen.set(unit, (numbers = new Set()))
    if (numbers.has(number)) return
    numbers.add(number)
    if (file === undefined) {
      const name = `${process.pid}-${threadId}-${Math.random().toString(36).slice(2)}`
      file = fs.openSync(path.join(folder, name), 'a')
    }
    write(file, `${number}\t${unit}\n`)
  }
}
