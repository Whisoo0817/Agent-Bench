# The agent under test

A copy of [JOI Agent](https://github.com/Whisoo0817/JOI_Agent) at commit 741718c, with its example spaces and tests left out. Added for the benchmark: `spaces/appworld`, which connects the agent to the simulated building (and to AppWorld), English texts (`JOI_LANG=en`), adjustable limits, and a clock that shows the time of the task. The remaining Korean texts are not used here.

The model has one tool, `js`. It runs short programs in a QuickJS sandbox, where `api.service__function({...})` calls the functions of the building and `ls`, `read` and `grep` search their documentation.
