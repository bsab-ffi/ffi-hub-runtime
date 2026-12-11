FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /app
COPY pom.xml .
COPY src ./src
RUN mvn -B package

FROM eclipse-temurin:21-jre
WORKDIR /app
COPY --from=build /app/target/ffi-demo-auth.jar ./app.jar
COPY start.sh ./start.sh
USER 10001:10001
ENTRYPOINT ["sh", "/app/start.sh"]
