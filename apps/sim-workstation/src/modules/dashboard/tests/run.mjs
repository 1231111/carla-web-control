import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('dashboard', ['test', ...process.argv.slice(2)])
