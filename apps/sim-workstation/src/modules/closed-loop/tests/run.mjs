import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('closed-loop', ['test', ...process.argv.slice(2)])
