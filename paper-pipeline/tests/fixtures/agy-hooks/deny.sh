#!/bin/sh
# paper-pipeline agy hook: read and drop the hook input, log one fixed word, print the decision
cat >/dev/null
printf '%s\n' 'deny' >> '<work>/deny.log'
printf '%s' '{"decision":"deny","reason":"paper-pipeline: tools are disabled for this call"}'
exit 0
