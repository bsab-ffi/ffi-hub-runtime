package se.bsab.demo;

import com.nimbusds.jose.jwk.JWKSet;
import com.nimbusds.jose.jwk.RSAKey;
import com.nimbusds.jose.jwk.source.ImmutableJWKSet;
import com.nimbusds.jose.jwk.source.JWKSource;
import com.nimbusds.jose.proc.SecurityContext;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.cert.CertificateException;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.security.interfaces.RSAPrivateKey;
import java.security.interfaces.RSAPublicKey;
import java.time.Duration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.regex.Pattern;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.annotation.Bean;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.converter.RsaKeyConverters;
import org.springframework.security.oauth2.core.AuthorizationGrantType;
import org.springframework.security.oauth2.core.ClientAuthenticationMethod;
import org.springframework.security.oauth2.core.OAuth2AuthenticationException;
import org.springframework.security.oauth2.core.OAuth2ErrorCodes;
import org.springframework.security.oauth2.server.authorization.authentication.X509ClientCertificateAuthenticationProvider;
import org.springframework.security.oauth2.server.authorization.client.InMemoryRegisteredClientRepository;
import org.springframework.security.oauth2.server.authorization.client.RegisteredClient;
import org.springframework.security.oauth2.server.authorization.client.RegisteredClientRepository;
import org.springframework.security.oauth2.server.authorization.config.annotation.web.configurers.OAuth2AuthorizationServerConfigurer;
import org.springframework.security.oauth2.server.authorization.settings.AuthorizationServerSettings;
import org.springframework.security.oauth2.server.authorization.settings.TokenSettings;
import org.springframework.security.oauth2.server.authorization.token.JwtEncodingContext;
import org.springframework.security.oauth2.server.authorization.token.OAuth2TokenCustomizer;
import org.springframework.security.web.SecurityFilterChain;

@SpringBootApplication
public class AuthServer {
    private static final Path CONFIG = Path.of("/config");
    private static final Pattern ENTITY_ID = Pattern.compile("^((?!-)[A-Za-z0-9-]{1,63}(?<!-)\\.)+[A-Za-z]{2,6}$");

    record ClientRegistration(String entityId, X509Certificate certificate) {}

    public static void main(String[] args) {
        SpringApplication.run(AuthServer.class, args);
    }

    @Bean
    Map<String, ClientRegistration> clientRegistrations() throws IOException, CertificateException {
        Properties properties = new Properties();
        try (var source = Files.newBufferedReader(CONFIG.resolve("clients.properties"))) {
            properties.load(source);
        }
        Map<String, ClientRegistration> registrations = new HashMap<>();
        var factory = CertificateFactory.getInstance("X.509");
        for (String id : properties.stringPropertyNames()) {
            if (!id.matches("[a-zA-Z0-9][a-zA-Z0-9_-]*")) {
                throw new IllegalArgumentException("Invalid client ID: " + id);
            }
            String consumerId = properties.getProperty(id).trim();
            if (!ENTITY_ID.matcher(consumerId).matches()) {
                throw new IllegalArgumentException("Invalid consumer EntityId for client: " + id);
            }
            try (var pem = Files.newInputStream(CONFIG.resolve("clients").resolve(id + ".pem"))) {
                var cert = (X509Certificate) factory.generateCertificate(pem);
                cert.checkValidity();
                if (registrations.values().stream().anyMatch(client -> client.certificate().equals(cert))) {
                    throw new IllegalArgumentException("Certificate already registered for another client: " + id);
                }
                registrations.put(id, new ClientRegistration(consumerId, cert));
            }
        }
        return Map.copyOf(registrations);
    }

    @Bean
    RegisteredClientRepository registeredClients(Map<String, ClientRegistration> registrations) {
        var clients = registrations.keySet().stream().map(id -> RegisteredClient.withId(id)
                .clientId(id)
                .clientAuthenticationMethod(ClientAuthenticationMethod.SELF_SIGNED_TLS_CLIENT_AUTH)
                .authorizationGrantType(AuthorizationGrantType.CLIENT_CREDENTIALS)
                .tokenSettings(TokenSettings.builder().accessTokenTimeToLive(Duration.ofMinutes(5)).build())
                .build()).toList();
        return new InMemoryRegisteredClientRepository(clients);
    }

    @Bean
    SecurityFilterChain endpoints(HttpSecurity http, Map<String, ClientRegistration> registrations) throws Exception {
        var oauth = OAuth2AuthorizationServerConfigurer.authorizationServer();
        http.securityMatcher(oauth.getEndpointsMatcher()).with(oauth, config -> config.clientAuthentication(auth ->
                auth.authenticationProviders(providers -> providers.forEach(provider -> {
                    if (provider instanceof X509ClientCertificateAuthenticationProvider x509) {
                        x509.setCertificateVerifier(context -> {
                            var expected = registrations.get(context.getRegisteredClient().getClientId()).certificate();
                            var chain = (X509Certificate[]) context.getAuthentication().getCredentials();
                            // Compare the entire certificate, independently of its subject and issuer.
                            if (!expected.equals(chain[0])) {
                                throw new OAuth2AuthenticationException(OAuth2ErrorCodes.INVALID_CLIENT);
                            }
                            try {
                                chain[0].checkValidity();
                            } catch (CertificateException exception) {
                                throw new OAuth2AuthenticationException(OAuth2ErrorCodes.INVALID_CLIENT);
                            }
                        });
                    }
                }))));
        return http.build();
    }

    @Bean
    OAuth2TokenCustomizer<JwtEncodingContext> ffiClaims(
            Map<String, ClientRegistration> registrations, @Value("${ffi.oauth.provider-id}") String providerId) {
        if (!ENTITY_ID.matcher(providerId).matches()) {
            throw new IllegalArgumentException("FFI_OAUTH_PROVIDER_ID must be a valid FFI EntityId");
        }
        return context -> context.getClaims()
                .audience(List.of("ffi-hub"))
                .claim("providerId", providerId)
                .claim("consumerId", registrations.get(context.getRegisteredClient().getClientId()).entityId());
    }

    @Bean
    AuthorizationServerSettings settings(@Value("${ffi.oauth.issuer}") String issuer) {
        return AuthorizationServerSettings.builder().issuer(issuer).tokenEndpoint("/auth/token").build();
    }

    @Bean
    JWKSource<SecurityContext> signingKeys() throws IOException {
        try (var publicPem = Files.newInputStream(CONFIG.resolve("signing-public.pem"));
             var privatePem = Files.newInputStream(CONFIG.resolve("signing.key"))) {
            RSAPublicKey publicKey = RsaKeyConverters.x509().convert(publicPem);
            RSAPrivateKey privateKey = RsaKeyConverters.pkcs8().convert(privatePem);
            var key = new RSAKey.Builder(publicKey).privateKey(privateKey).keyID("ffi-demo").build();
            return new ImmutableJWKSet<>(new JWKSet(key));
        }
    }
}
