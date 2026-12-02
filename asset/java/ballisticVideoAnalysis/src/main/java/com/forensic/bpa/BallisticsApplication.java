package com.forensic.bpa;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

import java.util.logging.Level;
import java.util.logging.Logger;

@SpringBootApplication
public class BallisticsApplication {
    private static final Logger LOGGER = Logger.getLogger(BallisticsApplication.class.getName());

    public static void main(String[] args) {
        Thread feedServer = new Thread(() -> {
            try {
                com.ballistics.Main.main(args);
            } catch (Exception e) {
                LOGGER.log(Level.SEVERE, "TCP video feed server stopped", e);
            }
        }, "tcp-video-feed");
        feedServer.setDaemon(true);
        feedServer.start();

        SpringApplication.run(BallisticsApplication.class, args);
    }
}
