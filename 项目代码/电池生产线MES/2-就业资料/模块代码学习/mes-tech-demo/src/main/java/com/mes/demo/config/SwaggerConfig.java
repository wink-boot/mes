package com.mes.demo.config;

import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import io.swagger.v3.oas.models.OpenAPI;
import io.swagger.v3.oas.models.info.Info;
import io.swagger.v3.oas.models.info.Contact;

/**
 * Swagger配置
 *
 * @author MES开发团队
 */
@Configuration
public class SwaggerConfig {
    
    @Bean
    public OpenAPI customOpenAPI() {
        return new OpenAPI()
                .info(new Info()
                        .title("MES技术亮点演示项目API文档")
                        .version("1.0.0")
                        .description("衢州鹏辉电池MES系统4个核心技术亮点演示接口")
                        .contact(new Contact()
                                .name("MES开发团队")
                                .url("")
                                .email("")));
    }
}
