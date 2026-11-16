-- 长任务探针：#eval 先打印 started（用于确认已进入 IO 执行阶段），再 sleep 5 秒。
def slowAction : IO Unit := do
  IO.println "started"
  IO.sleep 5000
  IO.println "slept-5s"
#eval slowAction
