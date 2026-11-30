.PHONY: all docker backend ai ai-bg gateway frontend simulator clean stop status \
        milvus-up milvus-down milvus-logs milvus-ps

all: docker backend ai-bg frontend simulator

# ----- Infrastructure -----
docker:
	docker compose up -d

docker-down:
	docker compose down

# ----- Milvus 向量库（etcd + minio + milvus standalone）-----
# 本机 Docker Desktop 需叠加 local 覆盖层；其他环境去掉最后一个 -f 即可
COMPOSE_LOCAL = docker compose -f docker-compose.yml -f docker-compose.dev.yml -f docker-compose.local.yml

milvus-up:
	$(COMPOSE_LOCAL) up -d etcd minio milvus

milvus-down:
	$(COMPOSE_LOCAL) stop etcd minio milvus

milvus-logs:
	$(COMPOSE_LOCAL) logs -f --tail=100 etcd minio milvus

milvus-ps:
	$(COMPOSE_LOCAL) ps etcd minio milvus

# ----- Java Backend -----
build:
	mvn clean package -DskipTests

auth:
	mvn spring-boot:run -pl mes-auth

gateway:
	mvn spring-boot:run -pl mes-gateway

workorder:
	mvn spring-boot:run -pl mes-workorder

process:
	mvn spring-boot:run -pl mes-process

quality:
	mvn spring-boot:run -pl mes-quality

dashboard:
	mvn spring-boot:run -pl mes-dashboard

backend: build
	$(MAKE) auth & $(MAKE) gateway & $(MAKE) workorder & $(MAKE) process & $(MAKE) quality & $(MAKE) dashboard

# ----- AI Service -----
ai:
	cd mes-ai-service && .venv/Scripts/python.exe -m src.main

# 供 make all 使用：后台运行，不阻塞后续目标
ai-bg:
	cd mes-ai-service && .venv/Scripts/python.exe -m src.main &

# ----- .NET Gateway -----
dotnet-gateway:
	cd mes-device-gateway/src/MesDeviceGateway && dotnet run

# ----- Frontend -----
frontend:
	cd mes-frontend && npm install && npm run dev

# ----- Simulator -----
simulator:
	cd mes-device-simulator-wpf && dotnet run

# ----- Utils -----
clean:
	rm -rf mes-ai-service/.venv mes-ai-service/src/**/__pycache__
	rm -rf mes-device-gateway/src/MesDeviceGateway/bin mes-device-gateway/src/MesDeviceGateway/obj
	rm -rf .opencode

stop:
	@powershell -NoProfile -Command "$$ports = 8081,8082,8083,8084,8085,9090,3000,8087,5000; foreach ($$p in $$ports) { Get-NetTCPConnection -LocalPort $$p -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $$_.OwningProcess -Force -ErrorAction SilentlyContinue; Write-Host \"[$$p] stopped\" } }"

status:
	@echo "=== Service Status ==="
	@for port in 8081 8082 8083 8084 8085 9090 3000 5173 8087 5000; do \
		netstat -ano | findstr ":$$port " | findstr "LISTENING" >/dev/null && echo "  [$$port] RUNNING" || echo "  [$$port] STOPPED"; \
	done
