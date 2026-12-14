#!/usr/bin/env node
const { spawnSync } = require('node:child_process')
const { resolve } = require('node:path')

const windows = process.platform === 'win32'
const bootstrap = "import sys; sys.path.insert(0, sys.argv.pop(1)); from agent_scorekit import main; sys.exit(main())"
const args = ['-IBS', '-c', bootstrap, resolve(__dirname, '..'), ...process.argv.slice(2)]
const result = spawnSync(windows ? 'py' : 'python3.12', windows ? ['-3.12', ...args] : args, { stdio: 'inherit' })
if (result.error) {
  console.error('Cannot launch CPython 3.12. Check that ' + (windows ? 'py -3.12' : 'python3.12') + ' is available.')
}
process.exitCode = result.status ?? (result.signal === 'SIGINT' ? 130 : 1)
