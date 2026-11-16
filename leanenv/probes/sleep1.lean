-- 短任务对照组：先打印 started，再 sleep 1 秒。
def shortAction : IO Unit := do
  IO.println "started"
  IO.sleep 1000
  IO.println "slept-1s"
#eval shortAction
