package com.example;

import org.mybatis.spring.annotation.MapperScan;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * @author robin
 */
@MapperScan("com.example.mapper")
@SpringBootApplication
public class OrderMyStateMachineApp {

    public static void main(String[] args) {
        SpringApplication.run(OrderMyStateMachineApp.class, args);
    }
}
