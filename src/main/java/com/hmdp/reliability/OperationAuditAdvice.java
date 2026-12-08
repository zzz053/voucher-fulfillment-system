package com.hmdp.reliability;

import com.hmdp.dto.Result;
import org.springframework.core.MethodParameter;
import org.springframework.http.MediaType;
import org.springframework.http.converter.HttpMessageConverter;
import org.springframework.http.server.ServerHttpRequest;
import org.springframework.http.server.ServerHttpResponse;
import org.springframework.http.server.ServletServerHttpRequest;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import org.springframework.web.servlet.mvc.method.annotation.ResponseBodyAdvice;

/** 只记录业务结果分类，不保存请求正文、令牌或异常详情。 */
@RestControllerAdvice
public class OperationAuditAdvice implements ResponseBodyAdvice<Object> {
  public static final String RESULT = "hmdp.audit.businessSuccess";

  @Override
  public boolean supports(
      MethodParameter method, Class<? extends HttpMessageConverter<?>> converter) {
    return true;
  }

  @Override
  public Object beforeBodyWrite(
      Object body,
      MethodParameter method,
      MediaType type,
      Class<? extends HttpMessageConverter<?>> converter,
      ServerHttpRequest request,
      ServerHttpResponse response) {
    if (body instanceof Result && request instanceof ServletServerHttpRequest) {
      ((ServletServerHttpRequest) request)
          .getServletRequest()
          .setAttribute(RESULT, ((Result<?>) body).getSuccess());
    }
    return body;
  }
}
