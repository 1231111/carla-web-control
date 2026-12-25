import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('data-center', ['test', ...process.argv.slice(2)])
