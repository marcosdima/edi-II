# Seguridad de las comunicaciones

## HTTP vs. HTTPS
- **Definición:** **HTTP** (*Hypertext Transfer Protocol*) es un protocolo de capa de aplicación que transmite solicitudes y respuestas sin ninguna protección criptográfica (cualquier intermediario puede leerlas o modificarlas). **HTTPS** es HTTP transportado sobre una sesión **TLS**.
- **¿Para qué sirve?:** Protege contra la lectura y la modificación de cabeceras, credenciales y cuerpos de mensajes en tránsito. No impide que un intermediario corte la conexión o bloquee el tráfico.
- **Aplicación en el proyecto:** Todo tráfico que llega al puerto `80` (HTTP) es redirigido permanentemente a HTTPS (`443`), de modo que las APIs `/api/chat/` y `/api/ai/` se consumen cifradas desde el exterior.
- **Ejemplo (`nginx/conf.d/proxy.conf`):**
  ```nginx
  server {
      listen 80;
      server_name localhost;
      return 301 https://$host$request_uri;
  }
  ```

## TLS (Transport Layer Security) y su relación histórica con SSL
- **Definición:** **TLS** es el protocolo criptográfico estándar que protege comunicaciones sobre TCP. **SSL** (*Secure Sockets Layer*, versiones 2.0 y 3.0) fue desarrollado por Netscape y TLS 1.0 se basó en SSL 3.0, aunque son protocolos distintos. SSL está obsoleto e inseguro, pero el término persiste en directivas de configuración (como `ssl_certificate` o `listen 443 ssl` en Nginx).
- **¿Para qué sirve?:** Provee un canal seguro sobre redes no confiables mediante algoritmos modernos, resistentes a ataques que afectaban a SSL/TLS antiguos (como POODLE o BEAST).
- **Aplicación en el proyecto:** Nginx restringe la negociación a `TLSv1.2` y `TLSv1.3`, deshabilitando protocolos heredados. `ssl_ciphers` excluye cifrados débiles (`MD5`, `3DES`, `aNULL`) **solo para TLS 1.2**: las suites de TLS 1.3 no se configuran con esa directiva y son todas AEAD.
- **Ejemplo (`nginx/conf.d/proxy.conf`):**
  ```nginx
  ssl_protocols TLSv1.2 TLSv1.3;
  ssl_ciphers HIGH:!aNULL:!MD5:!3DES;
  ssl_prefer_server_ciphers on;
  ```

## Confidencialidad, integridad y autenticación
TLS aporta tres propiedades distintas que no deben confundirse:
- **Confidencialidad:** los datos viajan cifrados; un tercero que capture paquetes no puede leer su contenido.
- **Integridad:** mediante códigos de autenticación de mensajes (MAC) o cifrado autenticado (AEAD, como AES-GCM o ChaCha20-Poly1305; TLS 1.3 solo admite AEAD) se detecta cualquier alteración en tránsito.
- **Autenticación:** la del servidor es la habitual en HTTPS y se hace mediante su certificado digital. La del cliente es opcional y se logra con **mTLS** (*mutual TLS*); este proyecto no lo usa. **Cifrar no equivale a autenticar:** una conexión puede estar cifrada contra un servidor impostor si el cliente no valida su certificado.

## Claves públicas/privadas y cifrado simétrico vs. asimétrico
- **Definición:**
  - **Cifrado asimétrico (clave pública/privada):** usa un par de claves matemáticamente relacionadas. Lo que se firma con la privada se verifica con la pública, y ciertos esquemas permiten acordar secretos de forma segura. Es computacionalmente costoso.
  - **Cifrado simétrico:** ambos extremos comparten una misma clave secreta de sesión. Es muy rápido para grandes volúmenes de tráfico.
- **¿Para qué sirve?:** TLS combina ambos (*criptografía híbrida*): usa criptografía asimétrica durante el *handshake* y deriva claves **simétricas** efímeras para cifrar los datos HTTP/WS de la sesión. Conviene distinguir dos operaciones:
  - **Autenticación:** el servidor prueba que posee la clave privada de su certificado mediante una firma digital (`CertificateVerify`).
  - **Acuerdo de claves:** ambos extremos establecen un secreto compartido con **ECDHE** (Diffie-Hellman de curva elíptica efímero). La clave pública del certificado no se usa para cifrar ese secreto, lo que da *forward secrecy*.
- **Aplicación en el proyecto:** `nginx/generate_certs.sh` genera una clave privada RSA de 2048 bits (`/etc/nginx/ssl/server.key`, permisos `600`) y su certificado (`/etc/nginx/ssl/server.crt`, permisos `644`).

## TLS Handshake: etapas principales
- **Definición:** secuencia inicial de mensajes sobre la conexión TCP en la que cliente y servidor negocian parámetros criptográficos, autentican al servidor y establecen las claves de sesión simétricas.
- **Etapas:**
  1. **ClientHello:** versiones TLS soportadas, suites de cifrado, extensiones (como SNI) y parámetros de intercambio de claves (*key share* ECDHE en TLS 1.3).
  2. **ServerHello y Certificado:** el servidor elige versión y cifrado, envía su certificado X.509 y demuestra posesión de la clave privada mediante una firma sobre el transcripto del handshake. En TLS 1.3 todo lo posterior al `ServerHello` ya viaja cifrado con las claves de handshake; en TLS 1.2 el certificado se envía en claro.
  3. **Validación y derivación de claves:** el cliente verifica vigencia, nombre (`SAN`) y cadena de confianza del certificado, y recién entonces envía su `Finished`. Ambos derivan las mismas claves simétricas de sesión.
  4. **Finished (de ambos lados):** cada extremo envía un mensaje que autentica todo el transcripto del handshake, lo que detecta cualquier manipulación de la negociación. En TLS 1.3 lo envía primero el servidor y luego el cliente; en TLS 1.2 el orden es inverso. Desde aquí comienza el tráfico HTTP o WebSocket cifrado.

El diagrama representa un handshake completo de **TLS 1.3**.

```mermaid
sequenceDiagram
    participant C as Cliente
    participant N as Nginx (reverse-proxy :443)
    Note over C,N: Conexión TCP establecida (SYN, SYN-ACK, ACK)
    C->>N: ClientHello (versiones, cipher suites, SNI, key share)
    N->>C: ServerHello (versión, cipher suite, key share)
    Note over C,N: Ambos derivan las claves de handshake, y desde acá todo va cifrado
    N->>C: Certificate X.509 (server.crt) + CertificateVerify (firma)
    N->>C: Finished
    Note over C: Valida el certificado (en local es autofirmado:<br/>los clientes de la CLI omiten la verificación con verify=False)
    C->>N: Finished
    Note over C,N: Claves de aplicación derivadas
    C->>N: Tráfico HTTP / WebSocket cifrado con clave simétrica
    N->>C: Respuestas cifradas con clave simétrica
```

## Certificados X.509, Autoridades Certificadoras (CA) y cadena de confianza
- **Definición:** un **certificado X.509** vincula una identidad (como `DNS:localhost` o `IP:127.0.0.1` en `Subject Alternative Name`) con una **clave pública**, un período de validez y la firma de un emisor. **Un certificado no cifra directamente la comunicación**: aporta la identidad y la clave pública necesarias para autenticar al servidor durante el handshake.
- **CA y cadena de confianza:** una **CA** (por ejemplo, Let's Encrypt o DigiCert) valida al solicitante y firma su certificado. El nivel de validación varía: Let's Encrypt usa validación de dominio (DV), que comprueba que el solicitante controla el dominio, no su identidad legal. Los sistemas operativos y navegadores confían en un almacén de **CAs raíz**; el cliente verifica la cadena de firmas hasta una raíz que ya tiene en su almacén de confianza.

```mermaid
flowchart TD
    A["Certificado del servidor"] -->|"firmado por"| B["CA intermedia"]
    B -->|"firmada por"| C["CA raíz"]
    C -->|"debe estar en"| D["Almacén de confianza del cliente"]
```

Para validar el nombre, los clientes actuales usan `Subject Alternative Name` (SAN); el `CN` quedó como campo heredado y no debe tratarse como equivalente.
- **Emitido por CA vs. autofirmado:**
  - Un certificado **emitido por una CA confiable** permite autenticación confiable sin advertencias.
  - Un certificado **autofirmado** está firmado con su propia clave privada. **Permite cifrar la comunicación, pero no proporciona autenticación confiable por defecto**, ya que cualquier tercero podría generar uno similar para el mismo nombre.
- **Aplicación en el proyecto:** durante el build de `nginx/Dockerfile` (y en el entrypoint `/docker-entrypoint.d/00-generate-certs.sh`) se genera un certificado autofirmado para `localhost` y `127.0.0.1`. Por eso `cli/client.py` usa `verify=False` en `requests` en este entorno académico. La pantalla del cliente ofrece **VERIFICAR TLS** para repetir una solicitud con validación estricta y mostrar el rechazo del certificado no confiable. En producción se reemplazaría por certificados de una CA (por ejemplo, mediante ACME / Let's Encrypt).
- **Ejemplo (`nginx/generate_certs.sh`):**
  ```bash
  openssl req -x509 -nodes -days 365 -newkey rsa:2048 \
      -keyout "$CERT_DIR/server.key" \
      -out "$CERT_DIR/server.crt" \
      -subj "/C=AR/ST=BuenosAires/L=Lujan/O=EdiII/CN=localhost" \
      -addext "subjectAltName=DNS:localhost,IP:127.0.0.1"
  ```

## Ataques Man-in-the-Middle (MITM)
- **Definición:** un intermediario intercepta y potencialmente altera la comunicación entre cliente y servidor, haciéndose pasar por ambos extremos.
- **Por qué importa:** TLS **no elimina por sí solo todos los riesgos de interceptación** si el cliente no valida el certificado. Si acepta cualquier certificado sin comprobar su cadena de confianza y su `SAN` (como con `verify=False` o ignorando alertas del navegador), un atacante MITM podría presentar su propio certificado. `verify=False` desactiva solo la **validación del certificado**: la conexión sigue cifrada con TLS, pero ya no se comprueba con quién se está hablando.
- **Aplicación en el proyecto:** el entorno ilustra el contraste entre laboratorio (autofirmado, sin verificación) y producción (validación estricta contra una CA confiable).
