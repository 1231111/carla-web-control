import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('cloud-control', ['test', ...process.argv.slice(2)])
