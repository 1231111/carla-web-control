import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('resources', ['test', ...process.argv.slice(2)])
