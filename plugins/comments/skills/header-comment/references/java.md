# Java 文件头与类文档

- Java 不写六字段文件头，也不把 `@Author` 等六个头字段并入类 Javadoc。
- 类、接口、枚举、记录等类型声明缺少 Javadoc 时，由 `cli/header_comment.py apply` 补多行类说明 Javadoc，只写类职责说明。

```java
/**
 * 示例服务。
 */
public class ExampleService {
}
```

- 脚本对 `.java` 文件不插入六字段文件头；`desc`/`descMap` 作为类说明，`descMap` 可用 `<相对路径>#<类名>` 覆盖单个类的说明，未提供说明时回退为「<类名> 类。」。
- 已有 Javadoc 不覆盖；文件内若残留独立六字段头块，应删除。
- 类 Javadoc 只写说明，不加作者、日期、文件路径等头字段。
