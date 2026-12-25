import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('projects', ['test', ...process.argv.slice(2)])
