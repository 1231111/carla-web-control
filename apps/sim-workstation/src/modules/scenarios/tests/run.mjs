import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('scenarios', ['test', ...process.argv.slice(2)])
