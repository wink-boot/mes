package com.mes.demo;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.scheduling.annotation.EnableAsync;

/**
 * MES技术亮点演示项目 - 启动类
 * 
 * @author MES开发团队
 */
@SpringBootApplication
@MapperScan("com.mes.demo.**.mapper")
@EnableAsync
public class MesTechDemoApplication {

    public static void main(String[] args) {
        SpringApplication.run(MesTechDemoApplication.class, args);
        System.out.println("\n========================================");
        System.out.println("MES技术亮点演示项目启动成功！");
        System.out.println("========================================");
        System.out.println("Swagger文档: http://localhost:8080/swagger-ui/");
        System.out.println("========================================");
        System.out.println("模块1-批次追溯: http://localhost:8080/api/trace/forward?batch=B001");
        System.out.println("模块2-设备采集: http://localhost:8080/api/device/test?serialNo=TEST001");
        System.out.println("模块3-立库对接: http://localhost:8080/api/wms/inbound?palletNo=P001");
        System.out.println("模块4-卷料FIFO: http://localhost:8080/api/fifo/recommend?type=正极片&length=1000&machine=A-1");
        System.out.println("========================================\n");
    }
}
