import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('evaluation', ['test', ...process.argv.slice(2)])
