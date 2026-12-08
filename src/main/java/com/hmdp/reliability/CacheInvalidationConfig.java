package com.hmdp.reliability;

import com.hmdp.utils.CacheClient;
import java.nio.charset.StandardCharsets;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.data.redis.connection.RedisConnectionFactory;
import org.springframework.data.redis.listener.ChannelTopic;
import org.springframework.data.redis.listener.RedisMessageListenerContainer;

@Configuration
public class CacheInvalidationConfig {
  @Bean
  public RedisMessageListenerContainer cacheInvalidations(
      RedisConnectionFactory connection, CacheClient cache) {
    RedisMessageListenerContainer listener = new RedisMessageListenerContainer();
    listener.setConnectionFactory(connection);
    listener.addMessageListener(
        (message, pattern) ->
            cache.invalidateLocalKey(new String(message.getBody(), StandardCharsets.UTF_8)),
        new ChannelTopic("hmdp.cache.invalidate"));
    return listener;
  }
}
