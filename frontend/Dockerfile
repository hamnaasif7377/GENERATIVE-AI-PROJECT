FROM nginx:1.27-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf

COPY app.html app.css app.js gallery.html viewer.html /usr/share/nginx/html/frontend/
COPY vendor /usr/share/nginx/html/frontend/vendor

EXPOSE 3000

CMD ["nginx", "-g", "daemon off;"]
