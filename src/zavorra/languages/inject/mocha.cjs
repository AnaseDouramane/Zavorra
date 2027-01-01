'use strict'
// Mocha runs all its files in one process: tell which one the code runs for.
if (process.__zv) {
  try {
    const where = require.resolve('mocha/lib/runnable', { paths: [process.cwd(), process.argv[1]] })
    const Runnable = require(where)
    const run = Runnable.prototype.run
    Runnable.prototype.run = function (done) {
      process.__zvfile = this.file || (this.parent && this.parent.file)
      return run.call(this, done)
    }
  } catch {}
}
