import LeanEnv.Basic

/-!
# LeanEnv.UsesBasic

演示 `lake env lean` 与裸 `lean` 的 LEAN_PATH 差异：
此模块 import 了项目库 `LeanEnv.Basic`，只有经 Lake 设置搜索路径后才能找到。
-/

#check LeanEnv.greeting
#eval LeanEnv.greeting
