FROM node:20-alpine AS builder

WORKDIR /app
COPY patient-app/package.json patient-app/package-lock.json ./
RUN npm ci

COPY patient-app/ ./

ARG EXPO_PUBLIC_API_URL=
ARG EXPO_PUBLIC_AUTH0_DOMAIN=
ARG EXPO_PUBLIC_AUTH0_CLIENT_ID=
ARG EXPO_PUBLIC_AUTH0_AUDIENCE=

ENV EXPO_PUBLIC_API_URL=$EXPO_PUBLIC_API_URL \
    EXPO_PUBLIC_AUTH0_DOMAIN=$EXPO_PUBLIC_AUTH0_DOMAIN \
    EXPO_PUBLIC_AUTH0_CLIENT_ID=$EXPO_PUBLIC_AUTH0_CLIENT_ID \
    EXPO_PUBLIC_AUTH0_AUDIENCE=$EXPO_PUBLIC_AUTH0_AUDIENCE

RUN npx expo export --platform web

FROM nginx:1.27-alpine
COPY patient-app/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=builder /app/dist /usr/share/nginx/html
EXPOSE 80
CMD ["nginx", "-g", "daemon off;"]
