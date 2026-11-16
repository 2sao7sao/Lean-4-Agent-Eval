-- 故意引用不存在的标识符。
-- 预期：exit code 1，诊断输出到 stdout（stderr 为空），文本含 "Unknown identifier"（首字母大写）。
#check thisNameDoesNotExist
theorem broken_ident : Nat := nonexistentFunction 1
