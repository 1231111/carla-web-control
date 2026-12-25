import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('tasks', ['test', ...process.argv.slice(2)])
