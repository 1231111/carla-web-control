import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('system', ['test', ...process.argv.slice(2)])
