import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('workstation', ['test', ...process.argv.slice(2)])
