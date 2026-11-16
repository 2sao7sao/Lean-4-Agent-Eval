-- 故意制造语法错误：括号不匹配。
-- 预期：exit code 1，诊断输出到 stdout（stderr 为空）。
theorem broken_syntax : Nat := (1 + )
