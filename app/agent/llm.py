from langchain.chat_models import init_chat_model

from app.conf.app_config import app_config

model_name = app_config.llm.model_name
api_base = app_config.llm.openai_api_base
api_key = app_config.llm.api_key

llm = init_chat_model(
    model=model_name,
    model_provider="openai",
    base_url=api_base,
    api_key=api_key,
    temperature=0
)

if __name__ == '__main__':
    print(api_base)
    print(api_key)
    print(model_name)
    for chunk in llm.stream("你是什么模型？"):
        print(chunk.text, end="", flush=True)
