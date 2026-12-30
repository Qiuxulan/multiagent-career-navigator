/** Resilient API client handling JSON, non-JSON, HTTP errors, timeouts, and aborts. */

export class ApiError extends Error {
  constructor(message, { status = 0, isNetworkError = false, isTimeout = false, isAbort = false, isNonJson = false } = {}) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.isNetworkError = isNetworkError;
    this.isTimeout = isTimeout;
    this.isAbort = isAbort;
    this.isNonJson = isNonJson;
  }
}

function defaultStatusMessage(status) {
  switch (status) {
    case 400:
      return '请求参数有误，请检查填写内容。';
    case 403:
      return '请求来源校验未通过，请确认通过同一本机地址（localhost 或 127.0.0.1）访问。';
    case 404:
      return '该讨论记录已不存在（可能因服务重启或超出最近 30 条记录上限被清理）。';
    case 409:
      return '当前已有进行中的任务或选择窗口，请先完成或等待后再试。';
    case 413:
      return '提交内容超过 80,000 字节上限，请精简问题或减少资料清单。';
    case 503:
      return '本地服务或模型配置暂时不可用，请检查服务状态后重试。';
    default:
      return status >= 500
        ? `服务端处理异常（HTTP ${status}），请稍后重试或检查本机日志。`
        : `请求失败（HTTP ${status}）。`;
  }
}

export async function api(url, options = {}) {
  const { timeoutMs = 0, signal: externalSignal, headers = {}, ...rest } = options;
  const controller = new AbortController();
  let timedOut = false;
  let timerId = null;

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      throw new ApiError('请求已取消', { isAbort: true });
    }
    externalSignal.addEventListener('abort', onExternalAbort, { once: true });
  }

  if (timeoutMs > 0) {
    timerId = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
  }

  let response;
  try {
    response = await fetch(url, {
      ...rest,
      signal: controller.signal,
      headers: {
        ...(rest.body !== undefined ? { 'Content-Type': 'application/json' } : {}),
        ...headers,
      },
    });
  } catch (err) {
    if (timedOut) {
      throw new ApiError('请求等待超时，请先检查左侧历史记录确认任务是否已创建。', {
        isNetworkError: true,
        isTimeout: true,
      });
    }
    if (err?.name === 'AbortError' || externalSignal?.aborted) {
      throw new ApiError('请求已取消', { isAbort: true });
    }
    throw new ApiError('无法连接到本地服务，请确认服务仍在运行（查询失败不代表后台任务已停止）。', {
      isNetworkError: true,
    });
  } finally {
    if (timerId) clearTimeout(timerId);
    if (externalSignal) externalSignal.removeEventListener('abort', onExternalAbort);
  }

  let rawText = '';
  try {
    rawText = await response.text();
  } catch {
    throw new ApiError('读取服务响应失败，请检查网络连接。', {
      status: response.status,
      isNetworkError: true,
    });
  }

  let body = null;
  let parsedOk = false;
  if (rawText.trim()) {
    try {
      body = JSON.parse(rawText);
      parsedOk = true;
    } catch {
      parsedOk = false;
    }
  }

  if (!response.ok) {
    const serverMsg = body && typeof body === 'object' && typeof body.error === 'string' && body.error.trim()
      ? body.error.trim()
      : defaultStatusMessage(response.status);
    throw new ApiError(serverMsg, {
      status: response.status,
      isNonJson: !parsedOk && rawText.trim().length > 0,
    });
  }

  if (!parsedOk) {
    throw new ApiError('服务返回了非预期格式的响应，请检查本地服务日志。', {
      status: response.status,
      isNonJson: true,
    });
  }

  return body;
}
